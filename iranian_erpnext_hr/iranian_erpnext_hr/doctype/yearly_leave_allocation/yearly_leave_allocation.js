frappe.ui.form.on("Yearly Leave Allocation", {
	refresh(frm) {
		if (frm.doc.docstatus === 0 && frm.perm[0].write) {
			frm.add_custom_button(__("List Employees"), async () => {
				if (!frm.doc.company || !frm.doc.year) {
					frappe.msgprint(__("Choose the company and the year first."));
					return;
				}
				await frm.call({ doc: frm.doc, method: "list_employees", freeze: true });
				frm.dirty();
				await frm.save();
			});
		}
	},
});
