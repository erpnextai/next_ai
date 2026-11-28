# Copyright (c) 2026, NextAI Team and contributors
# See license.txt

from types import SimpleNamespace
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from next_ai.ai import providers
from next_ai.next_ai.doctype.nextai_provider import nextai_provider as api


def new_provider(name, platform, **kwargs):
	return frappe.get_doc({"doctype": "NextAI Provider", "provider_name": name, "platform": platform, **kwargs})


class TestNextAIProvider(FrappeTestCase):
	def setUp(self):
		frappe.set_user("Administrator")

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()

	def test_api_key_required_for_hosted_platforms(self):
		with self.assertRaises(frappe.ValidationError):
			new_provider("_Test No Key", "OpenAI").insert()

	def test_api_key_optional_for_ollama(self):
		new_provider("_Test Ollama", "Ollama").insert()

	def test_base_url_required_for_openai_compatible(self):
		with self.assertRaises(frappe.ValidationError):
			new_provider("_Test Compat", "OpenAI Compatible").insert()

	def test_base_url_is_validated_and_normalised(self):
		with self.assertRaises(frappe.ValidationError):
			new_provider("_Test Bad URL", "Ollama", base_url="localhost:11434").insert()
		doc = new_provider("_Test Good URL", "Ollama", base_url=" http://ollama:11434/ ").insert()
		self.assertEqual(doc.base_url, "http://ollama:11434")

	def test_gemini_ignores_base_url(self):
		doc = new_provider("_Test Gemini URL", "Gemini", api_key="k", base_url="https://x.example.com").insert()
		self.assertFalse(doc.base_url)

	def test_default_provider_cannot_be_deleted(self):
		new_provider("_Test Default", "Ollama").insert()
		frappe.db.set_single_value("NextAI Settings", "provider", "_Test Default")
		with self.assertRaises(frappe.ValidationError):
			frappe.delete_doc("NextAI Provider", "_Test Default")

	def test_add_models(self):
		new_provider("_Test Ollama", "Ollama").insert()
		frappe.get_doc({"doctype": "NextAI Model Info", "model_name": "_test-groq-model", "platform": "Groq"}).insert()
		frappe.get_doc({"doctype": "NextAI Model Info", "model_name": "_test-inactive", "platform": "Ollama", "is_active": 0}).insert()

		result = api.add_models(
			"_Test Ollama",
			frappe.as_json([{"id": "_test-new", "label": "New"}, {"id": "_test-inactive"}, {"id": "_test-groq-model"}]),
		)
		self.assertEqual(result, {"added": ["_test-new"], "activated": ["_test-inactive"], "skipped": ["_test-groq-model"]})
		new = frappe.get_doc("NextAI Model Info", "_test-new")
		self.assertEqual((new.platform, new.is_active, new.verbose), ("Ollama", 1, "New"))
		self.assertEqual(frappe.db.get_value("NextAI Model Info", "_test-inactive", "is_active"), 1)

	def test_get_available_models_flags_existing(self):
		new_provider("_Test Ollama", "Ollama").insert()
		frappe.get_doc({"doctype": "NextAI Model Info", "model_name": "_test-exists", "platform": "Ollama"}).insert()
		listed = [{"id": "_test-exists", "label": None}, {"id": "_test-fresh", "label": None}]
		with patch.object(providers, "list_models", return_value=listed):
			models = {m["id"]: m for m in api.get_available_models("_Test Ollama")}
		self.assertTrue(models["_test-exists"]["exists"])
		self.assertFalse(models["_test-fresh"]["exists"])

	def test_test_connection(self):
		new_provider("_Test Ollama", "Ollama").insert()
		ok_llm = SimpleNamespace(invoke=lambda prompt: SimpleNamespace(content="OK"))
		with patch.object(providers, "get_chat_model", return_value=ok_llm):
			result = api.test_connection("_Test Ollama", "llama3")
		self.assertTrue(result["ok"])
		self.assertEqual(result["reply"], "OK")

		def refuse(prompt):
			raise ConnectionRefusedError("refused")

		with patch.object(providers, "get_chat_model", return_value=SimpleNamespace(invoke=refuse)):
			result = api.test_connection("_Test Ollama", "llama3")
		self.assertFalse(result["ok"])
		self.assertEqual(result["reason"], providers.error_message(providers.UNAVAILABLE))

	def test_admin_only_endpoints(self):
		new_provider("_Test Ollama", "Ollama").insert()
		frappe.set_user("Guest")
		# frappe.only_for() skips its check while in_test is set
		self._flags = patch.dict(frappe.local.flags, {"in_test": False})
		self._flags.start()
		self.addCleanup(self._flags.stop)
		for call in (
			lambda: api.test_connection("_Test Ollama", "m"),
			lambda: api.get_available_models("_Test Ollama"),
			lambda: api.add_models("_Test Ollama", "[]"),
		):
			with self.assertRaises(frappe.PermissionError):
				call()
