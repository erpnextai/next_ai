# Copyright (c) 2025, erpnextai@gmail.com and Contributors
# See license.txt

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils.password import set_encrypted_password

from next_ai.patches.v1_1 import migrate_settings_to_provider


class TestNextAISettings(FrappeTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		frappe.get_doc({"doctype": "NextAI Provider", "provider_name": "_Test Ollama", "platform": "Ollama"}).insert()
		frappe.get_doc({"doctype": "NextAI Provider", "provider_name": "_Test Groq", "platform": "Groq", "api_key": "k"}).insert()
		frappe.get_doc({"doctype": "NextAI Model Info", "model_name": "_test-llama", "platform": "Ollama", "is_active": 1}).insert()
		frappe.get_doc({"doctype": "NextAI Model Info", "model_name": "_test-groq", "platform": "Groq", "is_active": 1}).insert()

	def tearDown(self):
		frappe.db.rollback()
		frappe.clear_document_cache("NextAI Settings", "NextAI Settings")

	def test_platform_is_taken_from_provider(self):
		settings = frappe.get_doc("NextAI Settings")
		settings.update({"provider": "_Test Ollama", "model_name": "_test-llama", "fallback_models": []})
		settings.save()
		self.assertEqual(settings.platform, "Ollama")

	def test_model_must_match_provider_platform(self):
		settings = frappe.get_doc("NextAI Settings")
		settings.update({"provider": "_Test Ollama", "model_name": "_test-groq", "fallback_models": []})
		with self.assertRaises(frappe.ValidationError):
			settings.save()

	def test_fallback_model_must_match_its_provider(self):
		settings = frappe.get_doc("NextAI Settings")
		settings.update({"provider": "_Test Ollama", "model_name": "_test-llama"})
		settings.set("fallback_models", [{"provider": "_Test Groq", "model_name": "_test-llama"}])
		with self.assertRaises(frappe.ValidationError):
			settings.save()
		settings = frappe.get_doc("NextAI Settings")
		settings.update({"provider": "_Test Ollama", "model_name": "_test-llama"})
		settings.set("fallback_models", [{"provider": "_Test Groq", "model_name": "_test-groq"}])
		settings.save()
		self.assertEqual(settings.fallback_models[0].platform, "Groq")


class TestMigrateSettingsPatch(FrappeTestCase):
	"""next_ai.patches.v1_1.migrate_settings_to_provider"""

	def tearDown(self):
		frappe.db.rollback()
		frappe.clear_document_cache("NextAI Settings", "NextAI Settings")

	# The patch names the provider after the old platform. Use one that is
	# unlikely to exist so the test never touches a real provider.
	PLATFORM = "Ollama"

	def reset_settings(self):
		if frappe.db.exists("NextAI Provider", self.PLATFORM):
			self.skipTest(f"a NextAI Provider named {self.PLATFORM} already exists on this site")
		frappe.db.set_single_value("NextAI Settings", {"provider": None, "platform": self.PLATFORM})
		frappe.db.delete("__Auth", {"doctype": "NextAI Settings", "name": "NextAI Settings", "fieldname": "api_key"})

	def test_moves_old_api_key_to_provider(self):
		self.reset_settings()
		set_encrypted_password("NextAI Settings", "NextAI Settings", "old-key", "api_key")

		migrate_settings_to_provider.execute()

		self.assertEqual(frappe.db.get_single_value("NextAI Settings", "provider"), self.PLATFORM)
		provider = frappe.get_doc("NextAI Provider", self.PLATFORM)
		self.assertEqual(provider.platform, self.PLATFORM)
		self.assertEqual(provider.get_password("api_key"), "old-key")
		self.assertFalse(frappe.db.exists("__Auth", {"doctype": "NextAI Settings", "fieldname": "api_key"}))

		migrate_settings_to_provider.execute()  # idempotent
		self.assertEqual(frappe.db.count("NextAI Provider", {"name": self.PLATFORM}), 1)

	def test_no_old_key_does_nothing(self):
		self.reset_settings()
		migrate_settings_to_provider.execute()
		self.assertFalse(frappe.db.get_single_value("NextAI Settings", "provider"))
		self.assertFalse(frappe.db.exists("NextAI Provider", self.PLATFORM))
