# Copyright (c) 2026, NextAI Team and contributors
# For license information, please see license.txt

import time

import frappe
from frappe import _
from frappe.model.document import Document

from next_ai.ai import providers


class NextAIProvider(Document):
	def validate(self):
		if self.base_url:
			self.base_url = self.base_url.strip().rstrip("/")
			if not self.base_url.startswith(("http://", "https://")):
				frappe.throw(_("Base URL must start with http:// or https://"))
		if self.platform == providers.GEMINI:
			self.base_url = None
		# mandatory_depends_on is only enforced in the browser
		if self.platform in providers.BASE_URL_REQUIRED and not self.base_url:
			frappe.throw(_("Base URL is required for {0}.").format(self.platform))
		if self.enabled and self.platform not in providers.KEY_OPTIONAL and not self.get_password("api_key", raise_exception=False):
			frappe.throw(_("API Key is required for {0}.").format(self.platform))

	def on_trash(self):
		if frappe.db.get_single_value("NextAI Settings", "provider") == self.name:
			frappe.throw(_("This provider is the default in <b>NextAI Settings</b>. Choose another provider there first."))


def _provider(name):
	frappe.only_for("System Manager")
	return frappe.get_doc("NextAI Provider", name)


@frappe.whitelist()
def test_connection(provider: str, model: str = None):
	"""Send a tiny prompt to the provider and report the result."""
	doc = _provider(provider)
	model = model or frappe.db.get_value(
		"NextAI Model Info", {"platform": doc.platform, "is_active": 1}, "name", order_by="creation desc"
	)
	if not model:
		frappe.throw(_("No active model found for {0}. Use <b>Sync Models</b> first.").format(doc.platform))

	start = time.monotonic()
	try:
		reply = providers.get_chat_model(doc, model).invoke("Reply with the single word: OK")
	except frappe.ValidationError:
		raise
	except Exception as e:
		frappe.log_error(frappe.get_traceback(), f"NextAI: test connection failed for {provider}")
		kind = providers.classify_error(e)
		return {
			"ok": False,
			"model": model,
			"reason": providers.error_message(kind),
			"error": frappe.utils.escape_html(str(e)[:500]),
		}
	content = reply.content if isinstance(reply.content, str) else str(reply.content)
	return {
		"ok": True,
		"model": model,
		"latency": round(time.monotonic() - start, 2),
		"reply": frappe.utils.escape_html(content[:200]),
	}


@frappe.whitelist()
def get_available_models(provider: str):
	"""Models offered by the provider's API, flagged if already in NextAI Model Info."""
	doc = _provider(provider)
	try:
		models = providers.list_models(doc)
	except frappe.ValidationError:
		raise
	except Exception as e:
		frappe.log_error(frappe.get_traceback(), f"NextAI: listing models failed for {provider}")
		kind = providers.classify_error(e)
		frappe.throw(_("Could not fetch models from {0}: {1}").format(provider, providers.error_message(kind)))

	existing = dict(frappe.get_all("NextAI Model Info", fields=["name", "platform"], as_list=True))
	for m in models:
		m["exists"] = m["id"] in existing
		m["other_platform"] = existing.get(m["id"]) if existing.get(m["id"]) not in (None, doc.platform) else None
	return models


@frappe.whitelist()
def add_models(provider: str, models: str | list):
	"""Create (or re-activate) NextAI Model Info records for the given model ids."""
	doc = _provider(provider)
	models = frappe.parse_json(models) or []
	labels = {m["id"]: m.get("label") for m in models if isinstance(m, dict)}
	ids = [m["id"] if isinstance(m, dict) else m for m in models]

	added, activated, skipped = [], [], []
	for model_id in ids:
		existing_platform = frappe.db.get_value("NextAI Model Info", model_id, "platform")
		if existing_platform and existing_platform != doc.platform:
			skipped.append(model_id)
			continue
		if existing_platform:
			frappe.db.set_value("NextAI Model Info", model_id, "is_active", 1)
			activated.append(model_id)
			continue
		frappe.get_doc(
			{
				"doctype": "NextAI Model Info",
				"model_name": model_id,
				"platform": doc.platform,
				"verbose": labels.get(model_id),
				"is_active": 1,
			}
		).insert(ignore_permissions=True)
		added.append(model_id)

	return {"added": added, "activated": activated, "skipped": skipped}
