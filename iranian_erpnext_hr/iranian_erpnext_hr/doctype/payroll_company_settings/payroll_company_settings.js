frappe.ui.form.on("Payroll Company Settings", {
	setup(frm) {
		const of_company = () => ({ filters: { company: frm.doc.company } });
		frm.set_query("default_site", of_company);
		frm.set_query("overpayment_type", of_company);
		["guarantee_account", "guarantee_contra_account"].forEach((field) =>
			frm.set_query(field, () => ({
				filters: { company: frm.doc.company, is_group: 0, is_memorandum: 1, disabled: 0 },
			}))
		);
	},
});
