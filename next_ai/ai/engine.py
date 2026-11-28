"""
Shared runtime for every NextAI feature (field assistant, parsing, ...).

Responsibilities:
  * server-side access check
  * resolve the default provider/model from NextAI Settings
  * build the ordered list of fallback candidates
  * invoke the model with structured output, falling through candidates on
    rate limits / missing models / outages
  * usage logging with token counts and estimated cost
"""

import frappe
from frappe import _

from next_ai.ai import providers
from next_ai.ai.utils import nextai_usage_log_create

NEXTAI_ROLES = ("NextAI User", "System Manager")
MAX_PROMPT_LENGTH = 8000
# Bounds on models tried for one request, so a provider with dozens of synced
# models can't make a request hang. Explicit fallback rows get their own
# budget so auto-switching can never crowd them out.
MAX_AUTO_SWITCH = 4
MAX_FALLBACKS = 4


def check_access():
	"""The desk UI hides the NextAI button, but the API must enforce it too."""
	if frappe.session.user == "Administrator":
		return
	if not set(NEXTAI_ROLES) & set(frappe.get_roles()):
		frappe.throw(
			_("You are not permitted to use NextAI. Please ask your administrator for the <b>NextAI User</b> role."),
			frappe.PermissionError,
		)


class NextAIEngine:
	sub_type = "Text-to-Text"

	def __init__(self):
		self.settings = frappe.get_cached_doc("NextAI Settings")
		self.validate_settings()
		self.provider = providers.get_provider(self.settings.provider)
		self.current_model = self.settings.model_name
		self.used_provider = None

	# ------------------------------------------------------------------ setup

	def validate_settings(self):
		if not self.settings.get("provider"):
			frappe.throw(_("Provider is not set in <b>NextAI Settings</b>. Please configure a provider."))
		if not self.settings.model_name:
			frappe.throw(_("Model name is not set in <b>NextAI Settings</b>. Please configure the model name."))

	def validate_length(self, text: str):
		if text and len(text) > MAX_PROMPT_LENGTH:
			frappe.throw(
				_("Prompt length exceeds the maximum limit of {0} characters. Please shorten your prompt.").format(
					MAX_PROMPT_LENGTH
				)
			)

	def get_candidates(self) -> list:
		"""Ordered (provider_doc, model_name) pairs to try."""
		candidates = []
		seen = set()

		def add(provider, model) -> bool:
			if not model or (provider.name, model) in seen:
				return False
			seen.add((provider.name, model))
			candidates.append(frappe._dict(provider=provider, model=model))
			return True

		add(self.provider, self.settings.model_name)

		if self.settings.auto_switch_model_on_rpm:
			added = 0
			for model in frappe.get_all(
				"NextAI Model Info",
				filters={"platform": self.provider.platform, "is_active": 1},
				pluck="name",
				order_by="creation desc",
			):
				if added >= MAX_AUTO_SWITCH:
					break
				added += add(self.provider, model)

		added = 0
		for row in self.settings.get("fallback_models") or []:
			if added >= MAX_FALLBACKS:
				break
			if row.provider and frappe.db.get_value("NextAI Provider", row.provider, "enabled"):
				added += add(frappe.get_cached_doc("NextAI Provider", row.provider), row.model_name)

		return candidates

	# ----------------------------------------------------------------- invoke

	def invoke_structured(self, prompt, schema, log: dict = None):
		"""Invoke `schema`-structured output, falling back across candidates.

		Returns the parsed pydantic object. `log` holds extra Usage Log fields.
		"""
		failures = []

		for candidate in self.get_candidates():
			provider, model = candidate.provider, candidate.model
			try:
				llm = providers.get_chat_model(provider, model)
				parsed, raw = providers.invoke_structured(llm, provider.platform, schema, prompt)
			except frappe.ValidationError as e:
				# Our own configuration errors (missing key/package, ...): no point retrying
				# this provider, but a fallback on another provider may still work.
				failures.append((candidate, providers.OTHER, str(e)))
				frappe.clear_last_message()
				continue
			except Exception as e:
				kind = providers.classify_error(e)
				failures.append((candidate, kind, str(e)))
				frappe.log_error(
					f"Provider: {provider.name} ({provider.platform})\nModel: {model}\nKind: {kind}\n\n{frappe.get_traceback()}",
					f"NextAI: {model} failed ({kind})",
				)
				if kind == providers.NOT_FOUND:
					self.deactivate_model(provider, model)
				continue

			self.on_success(candidate, raw, prompt, parsed, log or {})
			return parsed

		self.throw_failure(failures)

	def on_success(self, candidate, raw, prompt, parsed, log):
		self.current_model = candidate.model
		self.used_provider = candidate.provider

		# Same behaviour as before multi-provider support: when we had to switch
		# to another model of the default provider (free-tier RPM), remember it
		# so the next request starts with a model that works.
		if candidate.provider.name == self.provider.name and candidate.model != self.settings.model_name:
			frappe.db.set_single_value("NextAI Settings", "model_name", candidate.model)
			frappe.clear_document_cache("NextAI Settings", "NextAI Settings")

		usage = getattr(raw, "usage_metadata", None) or {}
		frappe.enqueue(
			nextai_usage_log_create_internal,
			queue="short",
			enqueue_after_commit=True,
			platform=candidate.provider.platform,
			provider=candidate.provider.name,
			user=frappe.session.user,
			model_name=candidate.model,
			sub_type=self.sub_type,
			prompt=prompt if isinstance(prompt, str) else str(prompt),
			response=self.serialize_response(parsed),
			input_tokens=usage.get("input_tokens") or 0,
			output_tokens=usage.get("output_tokens") or 0,
			total_tokens=usage.get("total_tokens") or 0,
			estimated_cost=estimate_cost(candidate.model, usage),
			**log,
		)

	def serialize_response(self, parsed) -> str:
		return frappe.as_json(parsed.model_dump())

	def deactivate_model(self, provider, model):
		# A 404 from a self-hosted / custom base URL may just be a wrong URL,
		# so only auto-deactivate on the official hosted APIs.
		# Also never touch a model that belongs to another platform: a 404 there
		# means a misconfigured pairing, not a retired model.
		if (
			provider.platform in providers.HOSTED
			and not provider.base_url
			and frappe.db.get_value("NextAI Model Info", model, "platform") == provider.platform
		):
			frappe.db.set_value("NextAI Model Info", model, "is_active", 0)

	def throw_failure(self, failures):
		if not failures:
			frappe.throw(_("No model is available to handle this request. Please check <b>NextAI Settings</b>."))

		kinds = {kind for _c, kind, _m in failures}
		if kinds == {providers.RATE_LIMIT}:
			title = _(
				"<b>Rate limit</b> has been reached for all configured models. Please <b>try again later</b> or <b>upgrade your plan</b>."
			)
		else:
			title = _("NextAI could not get a response from any configured model.")

		lines = []
		for candidate, kind, message in failures:
			reason = providers.error_message(kind)
			if kind == providers.OTHER and message:
				# Our own frappe.throw messages are already user friendly
				reason = frappe.utils.strip_html(message)[:200]
			lines.append(f"<li><b>{frappe.utils.escape_html(candidate.model)}</b> ({frappe.utils.escape_html(candidate.provider.name)}): {reason}</li>")

		hint = ""
		if "System Manager" in frappe.get_roles():
			hint = "<br>" + _("Details are available in the <b>Error Log</b>.")
		frappe.throw(f"{title}<ul class='mt-2'>{''.join(lines)}</ul>{hint}", title=_("NextAI"))


def estimate_cost(model: str, usage: dict) -> float:
	if not usage:
		return 0
	rates = frappe.db.get_value(
		"NextAI Model Info", model, ["input_cost_per_million", "output_cost_per_million"], as_dict=True
	)
	if not rates:
		return 0
	return (
		(usage.get("input_tokens") or 0) * (rates.input_cost_per_million or 0)
		+ (usage.get("output_tokens") or 0) * (rates.output_cost_per_million or 0)
	) / 1_000_000


def nextai_usage_log_create_internal(**kwargs):
	try:
		nextai_usage_log_create(**kwargs)
	except Exception:
		frappe.log_error(frappe.get_traceback(), "Error in nextai_usage_log_create_internal")
