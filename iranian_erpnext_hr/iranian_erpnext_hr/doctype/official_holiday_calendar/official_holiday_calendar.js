frappe.ui.form.on("Official Holiday Calendar", {
	refresh(frm) {
		if (frm.perm[0]?.write) {
			frm.add_custom_button(__("Add Fixed Holidays"), () => {
				if (!frm.doc.year) frappe.throw(__("Enter the year first."));
				return frm.call("add_fixed_holidays").then(() => frm.dirty());
			});
		}
	},
});
