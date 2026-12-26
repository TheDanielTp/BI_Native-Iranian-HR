frappe.ui.form.on("Employee Onboarding", {
	refresh(frm) {
		if (frm.doc.docstatus !== 1 || !frm.doc.employee) return;
		if (!frappe.model.can_create("Employment Contract")) return;
		frm.add_custom_button(
			__("Employment Contract"),
			() => frappe.new_doc("Employment Contract", { employee: frm.doc.employee }),
			__("Create")
		);
	},
});
