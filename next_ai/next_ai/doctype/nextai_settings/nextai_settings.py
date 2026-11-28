# Copyright (c) 2025, erpnextai@gmail.com and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document


class NextAISettings(Document):
	def validate(self):
		if self.provider:
			self.platform = frappe.db.get_value("NextAI Provider", self.provider, "platform")
			self.validate_model(self.provider, self.platform, self.model_name, _("Model Name"))

		for row in self.fallback_models:
			row.platform = frappe.db.get_value("NextAI Provider", row.provider, "platform")
			self.validate_model(row.provider, row.platform, row.model_name, _("Fallback Models row {0}").format(row.idx))

	def validate_model(self, provider, platform, model, label):
		if not model:
			return
		model_platform = frappe.db.get_value("NextAI Model Info", model, "platform")
		if model_platform != platform:
			frappe.throw(
				_("{0}: model <b>{1}</b> belongs to {2}, but provider <b>{3}</b> is {4}.").format(
					label, model, model_platform, provider, platform
				)
			)

	def on_update(self):
		frappe.clear_document_cache("NextAI Settings", "NextAI Settings")
