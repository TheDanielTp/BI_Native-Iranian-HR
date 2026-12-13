frappe.ui.form.on("Salary Tax List", {
	refresh(frm) {
		if (frm.doc.docstatus === 1 && frm.doc.status === "Checked" && frm.perm[0] && frm.perm[0].submit) {
			frm.add_custom_button(__("Record the Acceptance"), () => {
				frappe.prompt(
					[
						{ fieldname: "accepted_on", fieldtype: "Date", label: __("Accepted On"), reqd: 1, default: frappe.datetime.get_today() },
						{ fieldname: "acceptance_number", fieldtype: "Data", label: __("Tracking Number"), reqd: 1 },
					],
					(values) => frm.call("accept", values).then(() => frm.reload_doc()),
					__("Record the Acceptance"),
					__("Record")
				);
			});
		}
		if (frm.doc.docstatus === 0 && !frm.is_new()) {
			frm.add_custom_button(__("Build Again"), () => {
				frm.dirty(); // a save without changes is skipped
				frm.save();
			});
		}
	},
});
