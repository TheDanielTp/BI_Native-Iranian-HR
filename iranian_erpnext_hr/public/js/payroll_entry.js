// A Payroll Entry of Iranian payroll belongs to a Payroll Month, which does everything the HRMS buttons would do.
frappe.ui.form.on("Payroll Entry", {
	refresh(frm) {
		const month = frm.doc.__onload?.payroll_month;
		// HRMS adds its bank button later, when the server has answered
		frm.events.add_bank_entry_button_of_hrms ??= frm.events.add_bank_entry_button;
		frm.events.add_bank_entry_button = month ? () => {} : frm.events.add_bank_entry_button_of_hrms;
		if (!month) return;
		frm.clear_custom_buttons();
		frm.disable_form();
		// HRMS offers Submit and Cancel; the server would refuse them
		frm.page.clear_primary_action();
		frm.page.clear_secondary_action();
		frm.add_custom_button(__("Payroll Month"), () => frappe.set_route("Form", "Payroll Month", month));
	},
});
