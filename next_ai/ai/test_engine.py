# Copyright (c) 2026, NextAI Team and contributors
# See license.txt
"""Engine tests: fallback order, logging, access control, prompts, parsing.

The model call (`providers.invoke_structured`) is mocked, so these run
offline and need no API keys.
"""

from types import SimpleNamespace
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from next_ai.ai import NextAILLM, engine, get_ai_response, providers
from next_ai.ai.parsing import NextAIParsing
from next_ai.ai.structured_output import NEXTAIBaseModel

GEMINI_MODELS = ["_test-gemini-a", "_test-gemini-b", "_test-gemini-c", "_test-gemini-d", "_test-gemini-e", "_test-gemini-f"]
CLAUDE_MODEL = "_test-claude"


def clear_caches():
	frappe.clear_document_cache("NextAI Settings", "NextAI Settings")
	for name in ("_Test Gemini", "_Test Claude"):
		frappe.clear_document_cache("NextAI Provider", name)


def make_error(name, status):
	err = type(name, (Exception,), {})("boom")
	err.status_code = status
	return err


class NextAITestCase(FrappeTestCase):
	"""Creates two providers, a set of models and default settings per test."""

	def setUp(self):
		frappe.set_user("Administrator")
		# Only our test models should be candidates for auto-switching
		frappe.db.set_value("NextAI Model Info", {"platform": ["in", ["Gemini", "Anthropic"]]}, "is_active", 0)

		for name, platform in (("_Test Gemini", "Gemini"), ("_Test Claude", "Anthropic")):
			frappe.get_doc(
				{"doctype": "NextAI Provider", "provider_name": name, "platform": platform, "api_key": "test-key"}
			).insert()

		# Created oldest→newest; candidates are ordered newest first after the default
		for i, model in enumerate(reversed(GEMINI_MODELS)):
			self.make_model(model, "Gemini", creation=f"2026-01-01 00:00:{i:02d}")
		self.make_model(CLAUDE_MODEL, "Anthropic", input_cost=2.0, output_cost=10.0)

		self.set_settings(model=GEMINI_MODELS[0], auto_switch=0, fallbacks=[])
		self.logged = []
		self.enqueue = patch("frappe.enqueue", side_effect=lambda fn, **kw: self.logged.append(kw))
		self.enqueue.start()

	def tearDown(self):
		self.enqueue.stop()
		frappe.set_user("Administrator")
		frappe.db.rollback()
		clear_caches()

	def make_model(self, name, platform, creation=None, input_cost=0, output_cost=0):
		doc = frappe.get_doc(
			{
				"doctype": "NextAI Model Info",
				"model_name": name,
				"platform": platform,
				"is_active": 1,
				"input_cost_per_million": input_cost,
				"output_cost_per_million": output_cost,
			}
		).insert()
		if creation:
			frappe.db.set_value("NextAI Model Info", doc.name, "creation", creation, update_modified=False)

	def set_settings(self, model, auto_switch, fallbacks, provider="_Test Gemini"):
		settings = frappe.get_doc("NextAI Settings")
		settings.provider = provider
		settings.model_name = model
		settings.auto_switch_model_on_rpm = auto_switch
		settings.set("fallback_models", [{"provider": p, "model_name": m} for p, m in fallbacks])
		settings.save()
		clear_caches()

	def run_llm(self, outcomes, user_input="i has went home", field_info=None):
		"""outcomes: {model: exception | response text}; returns (text, models tried)."""
		tried = []

		def fake_invoke(llm, platform, schema, prompt):
			model = llm.model
			tried.append(model)
			outcome = outcomes.get(model, make_error("NotFoundError", 404))
			if isinstance(outcome, Exception):
				raise outcome
			usage = {"input_tokens": 1000, "output_tokens": 500, "total_tokens": 1500}
			return schema(response=outcome), SimpleNamespace(usage_metadata=usage)

		with (
			patch.object(providers, "get_chat_model", side_effect=lambda provider, model: SimpleNamespace(model=model)),
			patch.object(providers, "invoke_structured", side_effect=fake_invoke),
		):
			llm = NextAILLM(template="Fix: {input}", user_input=user_input, field_info=field_info or {})
			return llm.get_llm_response(), tried


class TestFallback(NextAITestCase):
	def test_default_model_success_is_logged(self):
		text, tried = self.run_llm({GEMINI_MODELS[0]: "I went home."})
		self.assertEqual(text, "I went home.")
		self.assertEqual(tried, [GEMINI_MODELS[0]])
		log = self.logged[-1]
		self.assertEqual(log["provider"], "_Test Gemini")
		self.assertEqual(log["platform"], "Gemini")
		self.assertEqual(log["model_name"], GEMINI_MODELS[0])
		self.assertEqual(log["total_tokens"], 1500)
		self.assertEqual(log["response"], "I went home.")
		self.assertEqual(log["question"], "i has went home")

	def test_no_auto_switch_without_fallback_fails(self):
		with self.assertRaises(frappe.ValidationError) as ctx:
			self.run_llm({GEMINI_MODELS[0]: make_error("RateLimitError", 429)})
		self.assertIn("Rate limit", str(ctx.exception))

	def test_auto_switch_uses_next_model_and_remembers_it(self):
		self.set_settings(model=GEMINI_MODELS[0], auto_switch=1, fallbacks=[])
		text, tried = self.run_llm(
			{GEMINI_MODELS[0]: make_error("RateLimitError", 429), GEMINI_MODELS[1]: "ok from b"}
		)
		self.assertEqual(text, "ok from b")
		self.assertEqual(tried, GEMINI_MODELS[:2])
		self.assertEqual(frappe.db.get_single_value("NextAI Settings", "model_name"), GEMINI_MODELS[1])

	def test_cross_provider_fallback_does_not_change_default(self):
		self.set_settings(model=GEMINI_MODELS[0], auto_switch=0, fallbacks=[("_Test Claude", CLAUDE_MODEL)])
		text, tried = self.run_llm({GEMINI_MODELS[0]: make_error("ServiceUnavailable", 503), CLAUDE_MODEL: "from claude"})
		self.assertEqual(text, "from claude")
		self.assertEqual(tried, [GEMINI_MODELS[0], CLAUDE_MODEL])
		self.assertEqual(frappe.db.get_single_value("NextAI Settings", "model_name"), GEMINI_MODELS[0])
		# 1000 input × $2/M + 500 output × $10/M
		self.assertAlmostEqual(self.logged[-1]["estimated_cost"], 0.007)
		self.assertEqual(self.logged[-1]["provider"], "_Test Claude")

	def test_fallback_rows_are_not_crowded_out_by_auto_switch(self):
		self.set_settings(model=GEMINI_MODELS[0], auto_switch=1, fallbacks=[("_Test Claude", CLAUDE_MODEL)])
		llm = NextAILLM(template="{input}", user_input="x", field_info={})
		candidates = [(c.provider.name, c.model) for c in llm.get_candidates()]
		self.assertEqual(candidates[0], ("_Test Gemini", GEMINI_MODELS[0]))
		self.assertEqual(len(candidates), 1 + engine.MAX_AUTO_SWITCH + 1)
		self.assertEqual(candidates[-1], ("_Test Claude", CLAUDE_MODEL))

	def test_disabled_fallback_provider_is_skipped(self):
		self.set_settings(model=GEMINI_MODELS[0], auto_switch=0, fallbacks=[("_Test Claude", CLAUDE_MODEL)])
		frappe.db.set_value("NextAI Provider", "_Test Claude", "enabled", 0)
		clear_caches()
		llm = NextAILLM(template="{input}", user_input="x", field_info={})
		self.assertEqual([c.model for c in llm.get_candidates()], [GEMINI_MODELS[0]])

	def test_all_failures_are_listed(self):
		self.set_settings(model=GEMINI_MODELS[0], auto_switch=0, fallbacks=[("_Test Claude", CLAUDE_MODEL)])
		with self.assertRaises(frappe.ValidationError) as ctx:
			self.run_llm({GEMINI_MODELS[0]: make_error("RateLimitError", 429), CLAUDE_MODEL: make_error("AuthenticationError", 401)})
		message = str(ctx.exception)
		self.assertIn(GEMINI_MODELS[0], message)
		self.assertIn("rate limit reached", message)
		self.assertIn("invalid API key", message)

	def test_not_found_deactivates_hosted_model(self):
		self.set_settings(model=GEMINI_MODELS[0], auto_switch=0, fallbacks=[("_Test Claude", CLAUDE_MODEL)])
		self.run_llm({GEMINI_MODELS[0]: make_error("NotFoundError", 404), CLAUDE_MODEL: "ok"})
		self.assertEqual(frappe.db.get_value("NextAI Model Info", GEMINI_MODELS[0], "is_active"), 0)

	def test_not_found_on_custom_base_url_keeps_model(self):
		frappe.db.set_value("NextAI Provider", "_Test Claude", "base_url", "https://proxy.example.com")
		clear_caches()
		claude = frappe.get_doc("NextAI Provider", "_Test Claude")
		engine.NextAIEngine.deactivate_model(None, claude, CLAUDE_MODEL)
		self.assertEqual(frappe.db.get_value("NextAI Model Info", CLAUDE_MODEL, "is_active"), 1)

	def test_not_found_never_deactivates_other_platform_model(self):
		gemini = frappe.get_doc("NextAI Provider", "_Test Gemini")
		engine.NextAIEngine.deactivate_model(None, gemini, CLAUDE_MODEL)
		self.assertEqual(frappe.db.get_value("NextAI Model Info", CLAUDE_MODEL, "is_active"), 1)


class TestPromptsAndAccess(NextAITestCase):
	def make_prompt(self, prompt, user_specific):
		frappe.get_doc(
			{
				"doctype": "NextAI Prompt",
				"ref_doctype": "Note",
				"field_label": "Content",
				"field_name": "content",
				"field_type": "Text Editor",
				"is_user_specific": user_specific,
				"user": "Administrator",  # mandatory field; ignored for org-wide prompts
				"prompt": prompt,
				"enable": 1,
			}
		).insert()

	def test_user_prompt_beats_org_prompt(self):
		if frappe.db.exists("NextAI Prompt", {"ref_doctype": "Note", "field_name": "content", "enable": 1}):
			self.skipTest("this site already has a NextAI Prompt for Note.content")
		self.make_prompt('ORG {Input} {"keep": 1}', 0)
		llm = NextAILLM(template="DEFAULT {input}", user_input="hello", field_info={"doctype": "Note", "key": "content"})
		self.assertEqual(llm.prompt, 'ORG hello {"keep": 1}')

		self.make_prompt("USER {input}", 1)
		llm = NextAILLM(template="DEFAULT {input}", user_input="hello", field_info={"doctype": "Note", "key": "content"})
		self.assertEqual(llm.prompt, "USER hello")

	def test_builtin_template_without_custom_prompt(self):
		llm = NextAILLM(template="DEFAULT {input}", user_input="hello", field_info={"doctype": "Note", "key": "title"})
		self.assertEqual(llm.prompt, "DEFAULT hello")

	def test_prompt_lookup_is_not_injectable(self):
		llm = NextAILLM(
			template="DEFAULT {input}",
			user_input="x",
			field_info={"doctype": "ToDo' OR '1'='1", "key": "description' OR '1'='1"},
		)
		self.assertEqual(llm.prompt, "DEFAULT x")

	def test_prompt_too_long(self):
		with self.assertRaises(frappe.ValidationError):
			NextAILLM(template="{input}", user_input="x" * (engine.MAX_PROMPT_LENGTH + 1), field_info={})

	def test_unsupported_field_type(self):
		with self.assertRaises(frappe.ValidationError):
			get_ai_response(type="Attach", value="x")

	def test_user_without_role_is_blocked(self):
		user = frappe.get_doc(
			{"doctype": "User", "email": "_test_nextai_norole@example.com", "first_name": "No Role", "send_welcome_email": 0}
		).insert(ignore_permissions=True)
		frappe.set_user(user.name)
		with self.assertRaises(frappe.PermissionError):
			get_ai_response(type="Small Text", value="hi")

	def test_user_with_nextai_role_is_allowed(self):
		user = frappe.get_doc(
			{"doctype": "User", "email": "_test_nextai_user@example.com", "first_name": "NextAI", "send_welcome_email": 0}
		).insert(ignore_permissions=True)
		user.add_roles("NextAI User")
		frappe.set_user(user.name)
		engine.check_access()  # must not raise

	def test_missing_settings(self):
		frappe.db.set_single_value("NextAI Settings", "provider", None)
		clear_caches()
		with self.assertRaises(frappe.ValidationError):
			NextAILLM(template="{input}", user_input="x", field_info={})


class TestParsing(NextAITestCase):
	def make_parsing(self, details):
		return frappe.get_doc({"doctype": "NextAI Parsing", "doc": "ToDo", "parsing_details": details}).insert().name

	def test_dynamic_schema_and_response(self):
		name = self.make_parsing(
			[
				{"field_name": "description", "field_type": "Small Text"},
				{"field_name": "date", "field_type": "Date"},
				{"field_name": "priority", "field_type": "Select", "description": "Low, Medium or High"},
				{"field_name": "assigned_by", "field_type": "Link"},  # inactive type: skipped
			]
		)

		def fake_invoke(llm, platform, schema, prompt):
			self.assertEqual(set(schema.model_fields), {"description", "date", "priority"})
			self.assertIn("call supplier", prompt)
			return schema(description="Call supplier", date="2026-12-01", priority="High"), SimpleNamespace(usage_metadata={})

		with (
			patch.object(providers, "get_chat_model", side_effect=lambda provider, model: SimpleNamespace(model=model)),
			patch.object(providers, "invoke_structured", side_effect=fake_invoke),
		):
			result = NextAIParsing({"doctype": "ToDo", "name": name, "message": "call supplier by 1 dec"}).get_response()

		self.assertEqual(result["priority"], "High")
		self.assertEqual(str(result["date"]), "2026-12-01")
		self.assertEqual(self.logged[-1]["sub_type"], "Parsing")

	def test_no_supported_fields(self):
		name = self.make_parsing([{"field_name": "assigned_by", "field_type": "Link"}])
		with self.assertRaises(frappe.ValidationError):
			NextAIParsing({"doctype": "ToDo", "name": name, "message": "x"}).get_response()
