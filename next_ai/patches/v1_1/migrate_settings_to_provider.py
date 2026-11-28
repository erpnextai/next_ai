"""
Multi-provider support moved the API key from NextAI Settings to the new
NextAI Provider doctype. Create a provider from the old settings so existing
installations keep working after `bench migrate`.
"""

import frappe
from frappe.utils.password import get_decrypted_password


def execute():
	if frappe.db.get_single_value("NextAI Settings", "provider"):
		return

	api_key = get_decrypted_password("NextAI Settings", "NextAI Settings", "api_key", raise_exception=False)
	if not api_key:
		return  # never configured: nothing to migrate

	# `platform` is still in tabSingles even though the field is now fetched
	platform = frappe.db.get_single_value("NextAI Settings", "platform") or "Gemini"
	name = platform

	if not frappe.db.exists("NextAI Provider", name):
		provider = frappe.new_doc("NextAI Provider")
		provider.provider_name = name
		provider.platform = platform
		provider.enabled = 1
		provider.api_key = api_key
		provider.insert(ignore_permissions=True)

	frappe.db.set_single_value("NextAI Settings", {"provider": name, "platform": platform}, update_modified=False)

	# The key now lives on the provider; drop the orphaned copy.
	frappe.db.delete("__Auth", {"doctype": "NextAI Settings", "name": "NextAI Settings", "fieldname": "api_key"})
