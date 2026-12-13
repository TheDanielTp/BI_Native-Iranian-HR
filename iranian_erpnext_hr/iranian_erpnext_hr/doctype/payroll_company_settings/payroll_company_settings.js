frappe.ui.form.on("Payroll Company Settings", {
	setup(frm) {
		const of_company = () => ({ filters: { company: frm.doc.company } });
		frm.set_query("default_site", of_company);
		frm.set_query("overpayment_type", of_company);
	},
});
