// Copyright (c) 2026, NextAI Team and contributors
// For license information, please see license.txt

const NEXTAI_PROVIDER_HELP = {
	"Gemini": 'Create a key at <a href="https://aistudio.google.com/apikey" target="_blank">Google AI Studio</a>.',
	"OpenAI": 'Create a key at <a href="https://platform.openai.com/api-keys" target="_blank">platform.openai.com</a>. Set Base URL only for proxies or Azure-style gateways.',
	"Anthropic": 'Create a key in the <a href="https://console.anthropic.com/" target="_blank">Claude Console</a>.',
	"Groq": 'Create a key at <a href="https://console.groq.com/keys" target="_blank">console.groq.com</a>.',
	"Ollama": 'Runs models on your own server, so data never leaves your infrastructure. Base URL defaults to <code>http://localhost:11434</code>; API Key is only needed for hosted/secured Ollama.',
	"OpenAI Compatible": 'Any service exposing the OpenAI Chat Completions API: OpenRouter (<code>https://openrouter.ai/api/v1</code>), DeepSeek (<code>https://api.deepseek.com</code>), Together, LM Studio, vLLM, LiteLLM proxy, etc.',
};

const NEXTAI_PROVIDER_METHOD = "next_ai.next_ai.doctype.nextai_provider.nextai_provider.";

frappe.ui.form.on("NextAI Provider", {
	refresh(frm) {
		render_help(frm);
		if (frm.is_new()) return;

		frm.add_custom_button(__("Test Connection"), () => test_connection(frm));
		frm.add_custom_button(__("Sync Models"), () => sync_models(frm));
		frm.add_custom_button(__("View Models"), () =>
			frappe.set_route("List", "NextAI Model Info", { platform: frm.doc.platform })
		);
	},
	platform(frm) {
		render_help(frm);
	},
});

function render_help(frm) {
	const help = NEXTAI_PROVIDER_HELP[frm.doc.platform];
	frm.get_field("help_html").$wrapper.html(
		help ? `<div class="alert alert-info small mb-0">${help}</div>` : ""
	);
}

function test_connection(frm) {
	if (frm.is_dirty()) {
		frappe.msgprint(__("Please save the provider first."));
		return;
	}
	frappe.call({
		method: NEXTAI_PROVIDER_METHOD + "test_connection",
		args: { provider: frm.doc.name },
		freeze: true,
		freeze_message: __("Contacting {0}...", [frm.doc.platform]),
		callback(r) {
			const res = r.message || {};
			if (res.ok) {
				frappe.msgprint({
					title: __("Connection successful"),
					indicator: "green",
					message: __("Model <b>{0}</b> replied in {1}s: <i>{2}</i>", [res.model, res.latency, res.reply]),
				});
			} else {
				frappe.msgprint({
					title: __("Connection failed"),
					indicator: "red",
					message: __("Model <b>{0}</b>: {1}", [res.model, res.reason]) +
						`<pre class="mt-3 small" style="white-space: pre-wrap">${res.error || ""}</pre>`,
				});
			}
		},
	});
}

function sync_models(frm) {
	if (frm.is_dirty()) {
		frappe.msgprint(__("Please save the provider first."));
		return;
	}
	frappe.call({
		method: NEXTAI_PROVIDER_METHOD + "get_available_models",
		args: { provider: frm.doc.name },
		freeze: true,
		freeze_message: __("Fetching models from {0}...", [frm.doc.platform]),
		callback(r) {
			const models = r.message || [];
			if (!models.length) {
				frappe.msgprint(__("The provider did not return any chat models."));
				return;
			}
			show_model_picker(frm, models);
		},
	});
}

function show_model_picker(frm, models) {
	const options = models.map((m) => ({
		value: m.id,
		label: frappe.utils.escape_html(m.label && m.label !== m.id ? `${m.id} (${m.label})` : m.id) +
			(m.exists ? ` <span class="text-muted">· ${__("added")}</span>` : "") +
			(m.other_platform ? ` <span class="text-warning">· ${__("used by {0}", [m.other_platform])}</span>` : ""),
		checked: 0,
	}));

	const d = new frappe.ui.Dialog({
		title: __("Select models to add ({0} available)", [models.length]),
		size: "large",
		fields: [
			{
				fieldtype: "Data",
				fieldname: "search",
				label: __("Search"),
				onchange() {
					const term = (d.get_value("search") || "").toLowerCase();
					d.fields_dict.models.$wrapper.find(".checkbox").each(function () {
						const value = $(this).find("input").attr("data-unit") || "";
						$(this).toggle(value.toLowerCase().includes(term));
					});
				},
			},
			{ fieldtype: "MultiCheck", fieldname: "models", options, columns: 2 },
		],
		primary_action_label: __("Add Selected"),
		primary_action(values) {
			const selected = values.models || [];
			if (!selected.length) {
				frappe.msgprint(__("Select at least one model."));
				return;
			}
			const labels = Object.fromEntries(models.map((m) => [m.id, m.label]));
			frappe.call({
				method: NEXTAI_PROVIDER_METHOD + "add_models",
				args: {
					provider: frm.doc.name,
					models: selected.map((id) => ({ id, label: labels[id] })),
				},
				freeze: true,
				callback(r) {
					const res = r.message || {};
					d.hide();
					let msg = __("Added: {0}, re-activated: {1}.", [res.added.length, res.activated.length]);
					if (res.skipped.length) {
						msg += "<br>" + __("Skipped (same id already used by another platform): {0}", [res.skipped.join(", ")]);
					}
					frappe.msgprint({ title: __("Models synced"), indicator: "green", message: msg });
				},
			});
		},
	});
	d.show();
}
