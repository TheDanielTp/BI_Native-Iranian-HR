frappe.ui.form.on("Payroll Recalculation", {
	setup(frm) {
		frm.set_query("payment_month", () => ({ filters: { company: frm.doc.company, status: "Open" } }));
		frm.set_query("payroll_month", "months", () => ({
			filters: { company: frm.doc.company, status: ["in", ["Filed", "Closed"]] },
		}));
		frm.set_query("employee", "employees", () => ({ filters: { company: frm.doc.company } }));
	},
	refresh(frm) {
		if (frm.is_new() || frm.doc.docstatus !== 0 || !frm.perm[0].write) return;
		const button = frm.add_custom_button(__("Calculate"), async () => {
			if (frm.is_dirty()) await frm.save();
			const { message: in_background } = await frm.call({ doc: frm.doc, method: "calculate", freeze: true });
			if (in_background) {
				frappe.show_alert(__("Many people: it is calculated in the background."));
			} else {
				frm.reload_doc();
			}
		});
		if (!frm.doc.calculated_on) {
			button.addClass("btn-primary");
			frm.page.clear_primary_action(); // nothing can be submitted yet
		} else if (!frm.doc.people.length && !frm.doc.problems.length) {
			frm.dashboard.set_headline(__("There is no difference."));
		}
	},
});
