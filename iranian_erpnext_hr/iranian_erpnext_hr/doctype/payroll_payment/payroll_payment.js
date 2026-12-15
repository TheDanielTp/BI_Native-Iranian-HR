// Paying wages, advances and on-account pay.
frappe.ui.form.on("Payroll Payment", {
	refresh(frm) {
		if (frm.doc.docstatus === 0 && !frm.is_new() && frm.perm[0].write) {
			frm.add_custom_button(__("List People"), async () => {
				if (frm.is_dirty()) await frm.save();
				await frm.call({ doc: frm.doc, method: "list_people", freeze: true });
				await frm.reload_doc();
			});
		}
		if (!frm.is_new() && frm.doc.rows?.length) {
			frm.add_custom_button(__("Bank List"), () =>
				open_url_post("/api/method/run_doc_method", {
					dt: frm.doctype,
					dn: frm.doc.name,
					method: "bank_list",
				})
			);
		}
		if (frm.doc.docstatus === 1 && ["Wages", "Settlement"].includes(frm.doc.kind) && frm.perm[0].submit) {
			frm.add_custom_button(__("Returned Transfers"), () => returned(frm));
		}
		const changed = (frm.doc.rows || []).filter((row) => row.sheba_changed).length;
		if (changed && frm.doc.docstatus === 0) {
			frm.dashboard.set_headline(
				__("The Sheba of {0} people changed since they were last paid.", [changed]),
				"orange"
			);
		}
	},
	kind(frm) {
		frm.toggle_reqd("recovery_months", frm.doc.kind === "Advance");
	},
});

function returned(frm) {
	const rows = frm.doc.rows.filter((row) => !row.returned);
	const dialog = new frappe.ui.Dialog({
		title: __("Returned Transfers"),
		fields: [
			{
				fieldname: "rows",
				fieldtype: "MultiCheck",
				label: __("Came back from the bank"),
				options: rows.map((row) => ({
					label: `${row.employee_name || row.employee}: ${format_currency(row.amount, "IRR")}`,
					value: row.name,
				})),
			},
		],
		primary_action_label: __("Return"),
		async primary_action({ rows: chosen }) {
			if (!chosen?.length) return;
			await frm.call({ doc: frm.doc, method: "return_rows", args: { rows: chosen }, freeze: true });
			dialog.hide();
			frm.reload_doc();
		},
	});
	dialog.show();
}

frappe.ui.form.on("Payroll Payment", {
	refresh(frm) {
		// a date in a locked period needs a reason from the role that may change it (design 15.4, I1)
		const locked = frm.doc.__onload && frm.doc.__onload.locked;
		frm.toggle_display("lock_reason", !!(locked || frm.doc.lock_reason));
		if (locked) frm.dashboard.set_headline_alert(frappe.utils.escape_html(locked), "orange");
	},
});
