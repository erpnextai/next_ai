"""
Provider layer for NextAI.

Every LLM call in the app goes through `get_chat_model`, so adding a new
platform only means adding it here (and to the `platform` Select options of
NextAI Provider / NextAI Model Info / NextAI Settings).

Provider SDKs are imported lazily: a site that only uses Gemini keeps working
even if, say, `langchain-anthropic` is not installed.
"""

import json

import frappe
import requests
from frappe import _

GEMINI = "Gemini"
OPENAI = "OpenAI"
ANTHROPIC = "Anthropic"
GROQ = "Groq"
OLLAMA = "Ollama"
OPENAI_COMPATIBLE = "OpenAI Compatible"

PLATFORMS = (GEMINI, OPENAI, ANTHROPIC, GROQ, OLLAMA, OPENAI_COMPATIBLE)

# Platforms that can run without an API key
KEY_OPTIONAL = (OLLAMA, OPENAI_COMPATIBLE)
# Platforms that cannot work without a base URL
BASE_URL_REQUIRED = (OPENAI_COMPATIBLE,)
# Hosted platforms whose 404 reliably means "this model id no longer exists"
HOSTED = (GEMINI, OPENAI, ANTHROPIC, GROQ)

DEFAULT_OLLAMA_URL = "http://localhost:11434"
DEFAULT_TIMEOUT = 60
# We do our own model fallback, so keep SDK-level retries low; otherwise a
# rate-limited model can block the request for a long time before we switch.
SDK_MAX_RETRIES = 1
ANTHROPIC_MAX_TOKENS = 8192

PACKAGES = {
	GEMINI: "langchain-google-genai",
	OPENAI: "langchain-openai",
	OPENAI_COMPATIBLE: "langchain-openai",
	ANTHROPIC: "langchain-anthropic",
	GROQ: "langchain-groq",
	OLLAMA: "langchain-ollama",
}


# --------------------------------------------------------------------------
# Error classification
# --------------------------------------------------------------------------

RATE_LIMIT = "rate_limit"
NOT_FOUND = "not_found"
AUTH = "auth"
UNAVAILABLE = "unavailable"
OTHER = "other"

def error_message(kind: str) -> str:
	"""User-facing text for an error kind, translated per request (a module-level
	dict of _() calls would freeze the language of whoever loaded the module)."""
	messages = {
		RATE_LIMIT: _("rate limit reached"),
		NOT_FOUND: _("model not found"),
		AUTH: _("invalid API key or access denied"),
		UNAVAILABLE: _("service unreachable or overloaded"),
		OTHER: _("unexpected error"),
	}
	return messages.get(kind, kind)


def classify_error(e: Exception) -> str:
	"""Map provider-specific exceptions to a small set of kinds.

	Uses duck typing (HTTP status + class names) so we don't have to import
	every SDK: openai/anthropic/groq expose `status_code`, ollama's
	ResponseError exposes `status_code`, google.api_core exposes `code`.
	"""
	status = getattr(e, "status_code", None)
	if not isinstance(status, int):
		code = getattr(e, "code", None)
		status = code if isinstance(code, int) else None

	names = " ".join(cls.__name__ for cls in type(e).__mro__)
	message = str(e)

	if status == 429 or "RateLimit" in names or "ResourceExhausted" in names:
		return RATE_LIMIT
	if (
		status in (401, 403)
		or any(n in names for n in ("Authentication", "PermissionDenied", "Unauthenticated"))
		or "API key not valid" in message
		or "API_KEY_INVALID" in message
	):
		return AUTH
	if status == 404 or "NotFound" in names:
		return NOT_FOUND
	if (
		(status and status >= 500)
		or isinstance(e, (ConnectionError, TimeoutError))
		or any(
			n in names
			for n in (
				"Connection",
				"ConnectError",
				"NetworkError",
				"TransportError",
				"Timeout",
				"ServiceUnavailable",
				"InternalServer",
				"Overloaded",
				"DeadlineExceeded",
			)
		)
	):
		return UNAVAILABLE
	return OTHER


# --------------------------------------------------------------------------
# Provider helpers
# --------------------------------------------------------------------------


def get_provider(name: str):
	"""Return an enabled NextAI Provider doc or throw a friendly error."""
	if not name or not frappe.db.exists("NextAI Provider", name):
		frappe.throw(_("NextAI Provider <b>{0}</b> does not exist. Please check <b>NextAI Settings</b>.").format(name))
	provider = frappe.get_cached_doc("NextAI Provider", name)
	if not provider.enabled:
		frappe.throw(_("NextAI Provider <b>{0}</b> is disabled.").format(name))
	return provider


def get_credentials(provider) -> tuple:
	api_key = provider.get_password("api_key", raise_exception=False) or None
	base_url = (provider.base_url or "").strip().rstrip("/") or None

	if not api_key and provider.platform not in KEY_OPTIONAL:
		frappe.throw(_("API Key is not set for NextAI Provider <b>{0}</b>.").format(provider.name))
	if not base_url and provider.platform in BASE_URL_REQUIRED:
		frappe.throw(_("Base URL is required for NextAI Provider <b>{0}</b>.").format(provider.name))
	return api_key, base_url


def _import_error(platform: str, e: ImportError):
	frappe.log_error(frappe.get_traceback(), f"NextAI: package missing for {platform}")
	frappe.throw(
		_("The Python package <b>{0}</b> is required for {1}. Ask your administrator to run <code>bench pip install {0}</code>.").format(
			PACKAGES.get(platform, "?"), platform
		)
	)


def get_chat_model(provider, model: str):
	"""Build a LangChain chat model for the given NextAI Provider doc."""
	platform = provider.platform
	api_key, base_url = get_credentials(provider)
	timeout = provider.request_timeout or DEFAULT_TIMEOUT

	try:
		if platform == GEMINI:
			from langchain_google_genai import ChatGoogleGenerativeAI

			# Pass the key explicitly: never via os.environ, which is shared by
			# every site served by this process.
			llm = ChatGoogleGenerativeAI(
				model=model, google_api_key=api_key, timeout=timeout, max_retries=SDK_MAX_RETRIES
			)
			_bound_gemini_client(llm, timeout)
			return llm

		if platform in (OPENAI, OPENAI_COMPATIBLE):
			from langchain_openai import ChatOpenAI

			return ChatOpenAI(
				model=model,
				# The OpenAI client insists on a key; local servers ignore it.
				api_key=api_key or "not-needed",
				base_url=base_url,
				timeout=timeout,
				max_retries=SDK_MAX_RETRIES,
			)

		if platform == ANTHROPIC:
			from langchain_anthropic import ChatAnthropic

			return ChatAnthropic(
				model=model,
				api_key=api_key,
				base_url=base_url,
				timeout=timeout,
				max_retries=SDK_MAX_RETRIES,
				max_tokens=ANTHROPIC_MAX_TOKENS,
			)

		if platform == GROQ:
			from langchain_groq import ChatGroq

			return ChatGroq(
				model=model, api_key=api_key, base_url=base_url, timeout=timeout, max_retries=SDK_MAX_RETRIES
			)

		if platform == OLLAMA:
			from langchain_ollama import ChatOllama

			client_kwargs = {"timeout": timeout}
			if api_key:
				client_kwargs["headers"] = {"Authorization": f"Bearer {api_key}"}
			return ChatOllama(model=model, base_url=base_url or DEFAULT_OLLAMA_URL, client_kwargs=client_kwargs)

	except ImportError as e:
		_import_error(platform, e)

	frappe.throw(_("Unsupported platform: {0}").format(platform))


def _bound_gemini_client(llm, timeout: float):
	"""Make Gemini respect our timeout and fail fast.

	langchain-google-genai 2.1 accepts `timeout` but never forwards it, so the
	underlying gRPC client uses its defaults: a 600s timeout and retrying 503
	("model is experiencing high demand") for up to 600s. That made requests
	hang for minutes instead of falling back to another model. Wrap the
	client's generate_content to pass our timeout and disable that retry.
	"""
	client = getattr(llm, "client", None)
	original = getattr(client, "generate_content", None)
	if original is None:
		return

	def generate_content(*args, **kwargs):
		kwargs.setdefault("timeout", timeout)
		kwargs.setdefault("retry", None)
		return original(*args, **kwargs)

	client.generate_content = generate_content


def with_structured_output(llm, platform: str, schema):
	"""Native structured output, using the method each platform handles best.

	- OpenAI / OpenAI Compatible: tool calling. Strict json_schema is rejected
	  by many OpenAI-compatible servers.
	- Groq: json_schema (Groq structured outputs). Forced tool calling fails
	  with `tool_use_failed` when a model such as gpt-oss answers in plain text.
	- Gemini / Anthropic / Ollama: the integration's default.
	`include_raw=True` gives us the raw message for token usage.
	"""
	if platform in (OPENAI, OPENAI_COMPATIBLE):
		return llm.with_structured_output(schema, method="function_calling", include_raw=True)
	if platform == GROQ:
		return llm.with_structured_output(schema, method="json_schema", include_raw=True)
	return llm.with_structured_output(schema, include_raw=True)


PLAIN_JSON_INSTRUCTION = """

# Output Format
Respond with ONLY a valid JSON object that matches the JSON schema below. Do not wrap it in markdown code fences and do not add any commentary.
{schema}
"""


def message_text(message) -> str:
	"""Text of an AI message; some providers return a list of content blocks."""
	content = getattr(message, "content", message)
	if isinstance(content, list):
		return "".join(
			block.get("text", "") if isinstance(block, dict) else str(block) for block in content
		)
	return content or ""


def _extract_json(text: str):
	text = text.strip()
	if text.startswith("```"):
		text = text.split("\n", 1)[1] if "\n" in text else ""
		text = text.rsplit("```", 1)[0]
	start, end = text.find("{"), text.rfind("}")
	if start == -1 or end <= start:
		raise ValueError("no JSON object in model output")
	return json.loads(text[start : end + 1])


def invoke_plain(llm, schema, prompt: str):
	"""Portable structured output: ask for JSON in the prompt and validate it.

	Used when the native method fails (unsupported by the model/server, the
	model ignored the tool, malformed output, ...). Works with any chat model.
	For single-string schemas such as NEXTAIBaseModel, a reply that isn't JSON
	is used as-is, because for text generation the answer itself is what we want.
	"""
	instruction = PLAIN_JSON_INSTRUCTION.format(schema=json.dumps(schema.model_json_schema()))
	raw = llm.invoke(prompt + instruction)
	text = message_text(raw)
	try:
		return schema.model_validate(_extract_json(text)), raw
	except Exception:
		fields = list(schema.model_fields)
		if len(fields) == 1 and schema.model_fields[fields[0]].annotation is str and text.strip():
			return schema.model_validate({fields[0]: text.strip()}), raw
		raise


def invoke_structured(llm, platform: str, schema, prompt: str):
	"""Native structured output first, then the portable plain-JSON mode.

	Returns (parsed, raw_message). Errors that a retry on the same model can't
	fix (rate limit, auth, model not found, outage) are re-raised immediately
	so the engine can move on to the next model.
	"""
	try:
		result = with_structured_output(llm, platform, schema).invoke(prompt)
		if result.get("parsed") is not None:
			return result["parsed"], result.get("raw")
		frappe.logger("next_ai").info(f"Native structured output failed, using plain JSON: {result.get('parsing_error')}")
	except Exception as e:
		if classify_error(e) != OTHER:
			raise
		frappe.logger("next_ai").info(f"Native structured output failed, using plain JSON: {e}")

	return invoke_plain(llm, schema, prompt)


# --------------------------------------------------------------------------
# Model discovery (used by the "Sync Models" button)
# --------------------------------------------------------------------------

_SKIP_WORDS = {
	GEMINI: ("embedding", "image", "tts", "live", "audio", "aqa", "native", "transcribe", "computer-use", "robotics", "banana"),
	OPENAI: ("audio", "realtime", "tts", "transcribe", "image", "search", "embedding", "instruct", "codex", "moderation"),
	GROQ: ("whisper", "tts", "guard", "playai", "distil"),
	OLLAMA: ("embed",),
	ANTHROPIC: (),
	OPENAI_COMPATIBLE: ("embed", "tts", "whisper"),
}


def _is_chat_model(platform: str, model_id: str) -> bool:
	lowered = model_id.lower()
	if any(word in lowered for word in _SKIP_WORDS.get(platform, ())):
		return False
	if platform == OPENAI:
		return lowered.startswith(("gpt-", "chatgpt-", "o1", "o3", "o4", "o5"))
	if platform == GEMINI:
		return lowered.startswith("gemini")
	return True


def list_models(provider) -> list:
	"""Return [{"id": ..., "label": ...}] of chat models offered by the provider."""
	platform = provider.platform
	api_key, base_url = get_credentials(provider)
	timeout = provider.request_timeout or DEFAULT_TIMEOUT
	models = []

	try:
		if platform == GEMINI:
			url = "https://generativelanguage.googleapis.com/v1beta/models"
			page_token = None
			while True:
				params = {"pageSize": 1000}
				if page_token:
					params["pageToken"] = page_token
				resp = requests.get(url, params=params, headers={"x-goog-api-key": api_key}, timeout=timeout)
				resp.raise_for_status()
				data = resp.json()
				for m in data.get("models", []):
					if "generateContent" in m.get("supportedGenerationMethods", []):
						models.append({"id": m["name"].removeprefix("models/"), "label": m.get("displayName")})
				page_token = data.get("nextPageToken")
				if not page_token:
					break

		elif platform in (OPENAI, OPENAI_COMPATIBLE):
			from openai import OpenAI

			client = OpenAI(api_key=api_key or "not-needed", base_url=base_url, timeout=timeout)
			models = [{"id": m.id, "label": None} for m in client.models.list()]

		elif platform == ANTHROPIC:
			from anthropic import Anthropic

			client = Anthropic(api_key=api_key, base_url=base_url, timeout=timeout)
			models = [{"id": m.id, "label": m.display_name} for m in client.models.list(limit=100)]

		elif platform == GROQ:
			from groq import Groq

			client = Groq(api_key=api_key, base_url=base_url, timeout=timeout)
			models = [{"id": m.id, "label": None} for m in client.models.list().data if getattr(m, "active", True)]

		elif platform == OLLAMA:
			from ollama import Client

			headers = {"Authorization": f"Bearer {api_key}"} if api_key else None
			client = Client(host=base_url or DEFAULT_OLLAMA_URL, headers=headers, timeout=timeout)
			models = [{"id": m.model, "label": None} for m in client.list().models]

	except ImportError as e:
		_import_error(platform, e)

	models = [m for m in models if _is_chat_model(platform, m["id"])]
	return sorted(models, key=lambda m: m["id"])
