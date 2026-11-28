# Copyright (c) 2026, NextAI Team and contributors
# See license.txt
"""Provider-layer tests. No network: LLMs are small fakes."""

from types import SimpleNamespace
from unittest.mock import patch

from frappe.tests.utils import FrappeTestCase
from pydantic import BaseModel

from next_ai.ai import providers
from next_ai.ai.prompt import render_prompt
from next_ai.ai.structured_output import NEXTAIBaseModel


def make_error(name, status=None, message="boom", bases=(Exception,)):
	cls = type(name, bases, {})
	err = cls(message)
	if status is not None:
		err.status_code = status
	return err


class ParsedTodo(BaseModel):
	description: str | None = None
	priority: str | None = None


class FakeLLM:
	"""Mimics the bits of a LangChain chat model that providers.py uses."""

	def __init__(self, native=None, plain="", native_error=None):
		self.native = native  # parsed object returned by native structured output
		self.native_error = native_error
		self.plain = plain  # text returned by a plain invoke
		self.calls = []
		self.structured_kwargs = None

	def with_structured_output(self, schema, **kwargs):
		self.structured_kwargs = kwargs
		llm = self

		class Runnable:
			def invoke(self, prompt):
				llm.calls.append("native")
				if llm.native_error:
					raise llm.native_error
				return {"parsed": llm.native, "raw": SimpleNamespace(usage_metadata={"total_tokens": 1}), "parsing_error": None}

		return Runnable()

	def invoke(self, prompt):
		self.calls.append("plain")
		return SimpleNamespace(content=self.plain, usage_metadata={"total_tokens": 2})


class TestClassifyError(FrappeTestCase):
	def test_status_codes(self):
		self.assertEqual(providers.classify_error(make_error("APIStatusError", 429)), providers.RATE_LIMIT)
		self.assertEqual(providers.classify_error(make_error("APIStatusError", 401)), providers.AUTH)
		self.assertEqual(providers.classify_error(make_error("APIStatusError", 403)), providers.AUTH)
		self.assertEqual(providers.classify_error(make_error("APIStatusError", 404)), providers.NOT_FOUND)
		self.assertEqual(providers.classify_error(make_error("APIStatusError", 529)), providers.UNAVAILABLE)

	def test_class_names(self):
		self.assertEqual(providers.classify_error(make_error("ResourceExhausted")), providers.RATE_LIMIT)
		self.assertEqual(providers.classify_error(make_error("NotFound")), providers.NOT_FOUND)
		self.assertEqual(providers.classify_error(make_error("ConnectError")), providers.UNAVAILABLE)
		self.assertEqual(providers.classify_error(make_error("APITimeoutError")), providers.UNAVAILABLE)
		self.assertEqual(providers.classify_error(ConnectionRefusedError("refused")), providers.UNAVAILABLE)

	def test_google_code_attribute(self):
		err = make_error("GoogleAPICallError")
		err.code = 429
		self.assertEqual(providers.classify_error(err), providers.RATE_LIMIT)

	def test_gemini_invalid_key_message(self):
		err = make_error("InvalidArgument", message="400 API key not valid. Please pass a valid API key.")
		self.assertEqual(providers.classify_error(err), providers.AUTH)

	def test_bad_request_is_other(self):
		# e.g. Groq "tool_use_failed": retryable on the same model in plain mode
		err = make_error("BadRequestError", 400, "Tool choice is required, but model did not call a tool")
		self.assertEqual(providers.classify_error(err), providers.OTHER)
		self.assertEqual(providers.classify_error(ValueError("bad json")), providers.OTHER)


class TestRenderPrompt(FrappeTestCase):
	def test_case_insensitive_placeholder(self):
		self.assertEqual(render_prompt("Fix: {Input}", "abc"), "Fix: abc")
		self.assertEqual(render_prompt("Fix: {INPUT}", "abc"), "Fix: abc")

	def test_other_braces_are_kept(self):
		# str.format() used to raise KeyError here
		self.assertEqual(render_prompt('Example {"a": 1} -> {input}', "x"), 'Example {"a": 1} -> x')

	def test_user_input_is_literal(self):
		self.assertEqual(render_prompt("{input}", r"C:\new\1 {input}"), r"C:\new\1 {input}")

	def test_none_input(self):
		self.assertEqual(render_prompt("Hi {input}!", None), "Hi !")


class TestStructuredOutput(FrappeTestCase):
	def test_method_per_platform(self):
		expected = {
			providers.OPENAI: "function_calling",
			providers.OPENAI_COMPATIBLE: "function_calling",
			providers.GROQ: "json_schema",
			providers.GEMINI: None,
			providers.ANTHROPIC: None,
			providers.OLLAMA: None,
		}
		for platform, method in expected.items():
			llm = FakeLLM()
			providers.with_structured_output(llm, platform, NEXTAIBaseModel)
			self.assertEqual(llm.structured_kwargs.get("method"), method, platform)
			self.assertTrue(llm.structured_kwargs["include_raw"])

	def test_native_success(self):
		llm = FakeLLM(native=NEXTAIBaseModel(response="ok"))
		parsed, raw = providers.invoke_structured(llm, providers.GROQ, NEXTAIBaseModel, "p")
		self.assertEqual(parsed.response, "ok")
		self.assertEqual(llm.calls, ["native"])

	def test_native_error_falls_back_to_plain_json(self):
		llm = FakeLLM(
			native_error=make_error("BadRequestError", 400, "tool_use_failed"),
			plain='```json\n{"description": "Call supplier", "priority": "High"}\n```',
		)
		parsed, raw = providers.invoke_structured(llm, providers.GROQ, ParsedTodo, "p")
		self.assertEqual(parsed.priority, "High")
		self.assertEqual(llm.calls, ["native", "plain"])
		self.assertEqual(raw.usage_metadata["total_tokens"], 2)

	def test_unparsed_native_falls_back(self):
		llm = FakeLLM(native=None, plain='Sure: {"response": "I went home."}')
		parsed, _raw = providers.invoke_structured(llm, providers.OPENAI, NEXTAIBaseModel, "p")
		self.assertEqual(parsed.response, "I went home.")

	def test_plain_text_accepted_for_single_string_schema(self):
		llm = FakeLLM(native_error=ValueError("bad"), plain="I went home.")
		parsed, _raw = providers.invoke_structured(llm, providers.OPENAI_COMPATIBLE, NEXTAIBaseModel, "p")
		self.assertEqual(parsed.response, "I went home.")

	def test_plain_text_rejected_for_multi_field_schema(self):
		llm = FakeLLM(native_error=ValueError("bad"), plain="not json")
		with self.assertRaises(Exception):
			providers.invoke_structured(llm, providers.OPENAI_COMPATIBLE, ParsedTodo, "p")

	def test_rate_limit_is_not_retried_on_same_model(self):
		llm = FakeLLM(native_error=make_error("RateLimitError", 429))
		with self.assertRaises(Exception):
			providers.invoke_structured(llm, providers.OPENAI, NEXTAIBaseModel, "p")
		self.assertEqual(llm.calls, ["native"])

	def test_message_text_content_blocks(self):
		msg = SimpleNamespace(content=[{"type": "text", "text": "Hello "}, {"type": "text", "text": "world"}])
		self.assertEqual(providers.message_text(msg), "Hello world")


class TestModelFilter(FrappeTestCase):
	def test_chat_model_filter(self):
		self.assertTrue(providers._is_chat_model(providers.OPENAI, "gpt-5-mini"))
		self.assertFalse(providers._is_chat_model(providers.OPENAI, "text-embedding-3-small"))
		self.assertFalse(providers._is_chat_model(providers.OPENAI, "gpt-4o-realtime-preview"))
		self.assertFalse(providers._is_chat_model(providers.OPENAI, "dall-e-3"))
		self.assertTrue(providers._is_chat_model(providers.GEMINI, "gemini-2.5-flash"))
		self.assertFalse(providers._is_chat_model(providers.GEMINI, "gemini-embedding-001"))
		self.assertFalse(providers._is_chat_model(providers.GROQ, "whisper-large-v3"))
		self.assertFalse(providers._is_chat_model(providers.OLLAMA, "nomic-embed-text"))
		self.assertTrue(providers._is_chat_model(providers.ANTHROPIC, "claude-haiku-5-5"))


class TestGeminiClientBounds(FrappeTestCase):
	def test_timeout_and_retry_are_forced(self):
		seen = {}

		def generate_content(*args, **kwargs):
			seen.update(kwargs)

		llm = SimpleNamespace(client=SimpleNamespace(generate_content=generate_content))
		providers._bound_gemini_client(llm, 42)
		llm.client.generate_content(request="r")
		self.assertEqual(seen["timeout"], 42)
		self.assertIsNone(seen["retry"])

	def test_missing_package_gives_friendly_error(self):
		provider = SimpleNamespace(platform=providers.OPENAI, name="X", request_timeout=10, base_url=None)
		with (
			patch.object(providers, "get_credentials", return_value=("k", None)),
			patch.dict("sys.modules", {"langchain_openai": None}),
		):
			with self.assertRaises(Exception) as ctx:
				providers.get_chat_model(provider, "gpt-x")
		self.assertIn("langchain-openai", str(ctx.exception))
