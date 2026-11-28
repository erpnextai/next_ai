import frappe
from frappe import _

from next_ai.ai.engine import NextAIEngine, check_access
from next_ai.ai.engine import nextai_usage_log_create_internal  # noqa: F401 (kept for already-queued jobs)
from next_ai.ai.prompt import PROMPTS, render_prompt
from next_ai.ai.structured_output import NEXTAIBaseModel


@frappe.whitelist(methods=["POST"])
def get_ai_response(**kwargs):
	check_access()

	field_type = kwargs.get("type")
	if field_type not in PROMPTS:
		frappe.throw(_("NextAI does not support the field type <b>{0}</b>.").format(field_type))

	nextai_llm = NextAILLM(template=PROMPTS[field_type], user_input=kwargs.get("value") or "", field_info=kwargs)
	message = nextai_llm.get_llm_response()
	return {"status_code": 200, "status": "sucess", "message": message}


class NextAILLM(NextAIEngine):
	"""Inline content generation / enhancement for text-type fields."""

	sub_type = "Text-to-Text"

	def __init__(self, template: str = None, user_input: str = None, field_info: dict = None):
		self.template = template
		self.user_input = user_input or ""
		self.field_info = field_info or {}

		self.prompt = self.get_prompt() or render_prompt(template, self.user_input)
		self.validate_length(self.prompt)

		super().__init__()

	def get_prompt(self):
		"""User-specific NextAI Prompt first, then the organisation-wide one."""
		doctype = self.field_info.get("doctype")
		fieldname = self.field_info.get("key")
		if not doctype:
			return None

		filters = {"ref_doctype": doctype, "field_name": fieldname, "enable": 1}
		prompt = frappe.db.get_value(
			"NextAI Prompt", {**filters, "is_user_specific": 1, "user": frappe.session.user}, "prompt"
		) or frappe.db.get_value("NextAI Prompt", {**filters, "is_user_specific": 0}, "prompt")

		return render_prompt(prompt, self.user_input) if prompt else None

	def get_llm_response(self) -> str:
		parsed = self.invoke_structured(
			self.prompt,
			NEXTAIBaseModel,
			log={
				"question": self.user_input,
				"ref_doctype": self.field_info.get("doctype"),
				"field_name": self.field_info.get("key"),
			},
		)
		return parsed.response

	def serialize_response(self, parsed) -> str:
		return parsed.response
