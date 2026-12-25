const CHANGE_REQUEST = "iranian_erpnext_hr.personnel.change_request";

frappe.ui.form.on("Employee Change Request", {
	async onload(frm) {
		if (frm.is_new() && !frm.doc.employee) {
			const { message } = await frappe.call(`${CHANGE_REQUEST}.own_employee`);
			if (message) frm.set_value("employee", message);
		}
	},
	refresh(frm) {
		if (frm.doc.docstatus === 0 && !frm.is_new() && frappe.model.can_submit("Employee Change Request")) {
			frm.set_intro(__("Submitting approves the request and changes the employee file."), "blue");
			frm.add_custom_button(__("Reject"), () =>
				frappe.prompt(
					{ fieldname: "note", fieldtype: "Small Text", label: __("Why"), reqd: 1 },
					async ({ note }) => {
						await frappe.call(`${CHANGE_REQUEST}.reject`, { name: frm.doc.name, note });
						frm.reload_doc();
					},
					__("Reject the Request"),
					__("Reject")
				)
			);
		}
	},
});
