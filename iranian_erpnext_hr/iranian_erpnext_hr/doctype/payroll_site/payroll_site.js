frappe.ui.form.on("Payroll Site", {
	setup(frm) {
		const of_company = (filters) => () => ({ filters: { company: frm.doc.company, ...filters } });
		frm.set_query("workshop", of_company());
		frm.set_query("project", of_company());
		frm.set_query("cost_center", of_company({ is_group: 0 }));
		frm.set_query("contract_row", () => ({ filters: { workshop: frm.doc.workshop } }));
	},
	workshop(frm) {
		frm.set_value("contract_row", null);
	},
});
