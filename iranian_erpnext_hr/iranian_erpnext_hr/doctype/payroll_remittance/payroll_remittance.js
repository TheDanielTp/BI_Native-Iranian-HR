// Copyright (c) 2026, Iranian ERPNext HR and contributors

frappe.ui.form.on("Payroll Remittance", {
	refresh(frm) {
		// a date in a locked period needs a reason from the role that may change it (design 15.4, I1)
		const locked = frm.doc.__onload && frm.doc.__onload.locked;
		frm.toggle_display("lock_reason", !!(locked || frm.doc.lock_reason));
		if (locked) frm.dashboard.set_headline_alert(frappe.utils.escape_html(locked), "orange");
	},
});
