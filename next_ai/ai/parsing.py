import frappe
from frappe import _
from pydantic import Field, create_model

from next_ai.ai.engine import NextAIEngine, check_access
from next_ai.ai.prompt import PARSING_PROMPT, render_prompt
from next_ai.ai.utils import get_parser_type_details


@frappe.whitelist(methods=["POST"])
def get_ai_parser_response(**kwargs):
	"""
	doctype: str - The name of the doctype to parse data for.
	name: str - The name of the NextAI Parsing document.
	message: str - The user input message to be parsed.
	"""
	check_access()
	data = frappe._dict(kwargs)

	missing = [f for f in ("doctype", "name", "message") if not data.get(f)]
	if missing:
		frappe.throw(_("Missing mandatory fields: {0}").format(", ".join(missing)))

	message = NextAIParsing(api_data=data).get_response()
	return {"status_code": 200, "status": "sucess", "message": message}


@frappe.whitelist(methods=["GET"])
def get_parser_fieldtype_details():
	parser_type_details = get_parser_type_details()
	return {"status_code": 200, "status": "sucess", "message": parser_type_details}


class NextAIParsing(NextAIEngine):
	"""Extract structured field values for a doctype from free text."""

	sub_type = "Parsing"

	def __init__(self, api_data: dict):
		self.api_data = api_data
		self.message = self.api_data.get("message")
		self.validate_length(self.message)

		self.parsing_fields = self.get_parsing_field_details()
		self.field_meta = get_parser_type_details()

		super().__init__()

	def get_prompt_message(self) -> str:
		return render_prompt(PARSING_PROMPT, self.message)

	def get_response(self) -> dict:
		parsed = self.invoke_structured(
			self.get_prompt_message(),
			self.build_dynamic_parser(),
			log={"question": self.message, "ref_doctype": self.api_data.get("doctype")},
		)
		return parsed.model_dump()

	def build_dynamic_parser(self):
		model_fields = {}

		for field_details in self.parsing_fields:
			fields_type_detail = self.field_meta.get(field_details["field_type"])
			if not fields_type_detail or not fields_type_detail["is_active"]:
				continue

			description = field_details.get("description") or fields_type_detail["default_description"]
			model_fields[field_details["field_name"]] = (
				fields_type_detail["type"] | None,
				Field(None, description=description),
			)

		if not model_fields:
			frappe.throw(_("No supported fields are configured in NextAI Parsing <b>{0}</b>.").format(self.api_data.get("name")))

		return create_model("DynamicBaseParser", **model_fields)

	def get_parsing_field_details(self) -> list:
		return frappe.db.get_all(
			"NextAI Parsing Details",
			filters={
				"parenttype": "NextAI Parsing",
				"parentfield": "parsing_details",
				"parent": self.api_data.get("name"),
			},
			fields=["*"],
			order_by="idx",
		)
