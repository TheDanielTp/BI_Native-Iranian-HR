// loaded for either template; the handlers of both are registered once
frappe.provide("iranian_payroll");

if (!iranian_payroll.boarding_templates) {
	iranian_payroll.boarding_templates = ["Employee Onboarding Template", "Employee Separation Template"];
	iranian_payroll.boarding_templates.forEach((doctype) =>
		frappe.ui.form.on(doctype, {
			refresh(frm) {
				if (!frm.perm[0].write) return;
				frm.add_custom_button(__("Add the Usual Tasks"), () => frm.trigger("add_usual_tasks"));
			},
			async add_usual_tasks(frm) {
				const { message: tasks } = await frappe.call("iranian_erpnext_hr.personnel.boarding.usual_tasks", {
					doctype: frm.doctype,
				});
				frm.doc.activities = (frm.doc.activities || []).filter((row) => row.activity_name);
				const present = new Set(frm.doc.activities.map((row) => row.activity_name));
				tasks
					.filter((row) => !present.has(row.activity_name))
					.forEach((row) => frm.add_child("activities", row));
				frm.refresh_field("activities");
				frm.dirty();
			},
		})
	);
}
