frappe.ui.form.on("Employee Settlement", {
	refresh(frm) {
		if (frm.doc.docstatus === 0 && !frm.is_new()) {
			frm.add_custom_button(__("Calculate"), () =>
				frm.call("calculate").then(() => frm.reload_doc())
			).addClass("btn-primary");
		}
		if (frm.doc.docstatus === 1) {
			frm.add_custom_button(__("Payroll Posting"), () =>
				frappe.set_route("List", "Payroll Posting", { employee_settlement: frm.doc.name })
			);
		}
		if (frm.doc.calculated_on) {
			frm.dashboard.set_headline(__("Calculated on {0}.", [frappe.datetime.str_to_user(frm.doc.calculated_on)]));
		}
	},
});
