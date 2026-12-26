frappe.ui.form.on("Payroll Item Batch", {
	setup(frm) {
		frm.set_query("payroll_month", () => ({ filters: { status: "Open" } }));
		const items = () => ({
			query: "iranian_erpnext_hr.iranian_erpnext_hr.doctype.payroll_item_batch.payroll_item_batch.batch_items",
			filters: { payroll_month: frm.doc.payroll_month },
		});
		const of_company = () => ({ filters: { company: frm.doc.company } });
		frm.set_query("salary_component", items);
		frm.set_query("salary_component", "rows", items);
		frm.set_query("employee", "rows", of_company);
		frm.set_query("appraisal_cycle", of_company);
		frm.set_query("appraisal_scale", of_company);
		frm.set_query("site", "rows", of_company);
	},
	refresh(frm) {
		iranian_payroll.add_sheet_buttons(frm);
		if (frm.doc.docstatus !== 0 || !frm.perm[0].write || !frm.doc.appraisal_cycle) return;
		frm.add_custom_button(__("List from Appraisal"), async () => {
			await frm.call({ doc: frm.doc, method: "fill_from_appraisal", freeze: true });
			frm.dirty();
			frm.refresh_fields();
		});
	},
	appraisal_cycle: (frm) => frm.trigger("refresh"),
});

frappe.ui.form.on("Payroll Item Batch Row", {
	rows_add(frm, cdt, cdn) {
		frappe.model.set_value(cdt, cdn, "salary_component", frm.doc.salary_component);
	},
});
