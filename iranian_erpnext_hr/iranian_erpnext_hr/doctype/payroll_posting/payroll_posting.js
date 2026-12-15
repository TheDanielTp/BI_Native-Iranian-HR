// The posting of a month's payroll: accounting checks the vouchers, then submits them.
frappe.ui.form.on("Payroll Posting", {
	refresh(frm) {
		if (frm.doc.docstatus === 0 && !frm.is_new() && frm.perm[0].write) {
			frm.add_custom_button(__("Check the Vouchers"), async () => {
				if (frm.is_dirty()) await frm.save();
				const { message: ok } = await frm.call({ doc: frm.doc, method: "check", freeze: true });
				await frm.reload_doc();
				frappe.show_alert({
					message: ok ? __("The vouchers can be posted.") : __("See the problems."),
					indicator: ok ? "green" : "red",
				});
			});
		}
		if (!frm.is_new()) {
			frm.add_custom_button(__("Cost by Site"), () =>
				frappe.set_route("query-report", "Payroll Cost by Site", { payroll_posting: frm.doc.name })
			);
		}
		if (frm.doc.checked_on && frm.doc.docstatus === 0) {
			frm.dashboard.set_headline(
				__("Checked on {0}.", [frappe.datetime.str_to_user(frm.doc.checked_on)])
			);
		}
	},
});

frappe.ui.form.on("Payroll Posting", {
	refresh(frm) {
		// a date in a locked period needs a reason from the role that may change it (design 15.4, I1)
		const locked = frm.doc.__onload && frm.doc.__onload.locked;
		frm.toggle_display("lock_reason", !!(locked || frm.doc.lock_reason));
		if (locked) frm.dashboard.set_headline_alert(frappe.utils.escape_html(locked), "orange");
	},
});
