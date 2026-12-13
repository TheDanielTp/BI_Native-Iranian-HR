frappe.ui.form.on("Headcount Approval", {
	setup(frm) {
		const of_company = () => ({ filters: { company: frm.doc.company } });
		frm.set_query("site", "rows", of_company);
		frm.set_query("department", "rows", of_company);
	},
});
