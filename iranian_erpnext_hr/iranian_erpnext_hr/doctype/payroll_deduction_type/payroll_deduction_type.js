frappe.ui.form.on("Payroll Deduction Type", {
	setup(frm) {
		frm.set_query("deduction_item", () => ({ filters: { type: "Deduction", disabled: 0 } }));
		frm.set_query("employer_item", () => ({ filters: { type: "Employer Contribution", disabled: 0 } }));
	},
});
