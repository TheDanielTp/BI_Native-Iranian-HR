frappe.ui.form.on("Payroll Provision", {
	refresh(frm) {
		if (frm.doc.docstatus === 0 && !frm.is_new()) {
			frm.add_custom_button(__("Calculate Again"), () => {
				frm.dirty(); // a save without changes is skipped
				frm.save();
			});
		}
		if (frm.doc.docstatus === 1) {
			frm.add_custom_button(__("Payroll Posting"), () =>
				frappe.set_route("List", "Payroll Posting", { payroll_provision: frm.doc.name })
			);
		}
	},
});
