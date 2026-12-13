frappe.ui.form.on("Payroll Policy", {
	refresh(frm) {
		if (frm.doc.docstatus === 0 && frm.perm[0]?.write) {
			frm.add_custom_button(__("Add Standard Items"), () => frm.call("add_standard_items").then(() => frm.dirty()));
		}
	},
});
