frappe.ui.form.on("Personnel Order", {
	setup(frm) {
		const of_company = () => ({ filters: { company: frm.doc.company } });
		frm.set_query("site", of_company);
		frm.set_query("department", of_company);
		frm.set_query("contract", () => ({ filters: { employee: frm.doc.employee, docstatus: ["!=", 2] } }));
		frm.set_query("salary_component", "items", () => ({
			query: "iranian_erpnext_hr.iranian_erpnext_hr.doctype.personnel_order.personnel_order.order_items",
			filters: { company: frm.doc.company, day: frm.doc.effective_from || frm.doc.issued_on },
		}));
	},
	refresh(frm) {
		if (frm.doc.docstatus === 1 && frm.doc.kind !== "End" && frappe.model.can_create("Personnel Order")) {
			// after a Suspension the next order is a Return or an End (design 15.4, P6)
			frm.add_custom_button(__("Next Order"), () =>
				frappe.new_doc("Personnel Order", { employee: frm.doc.employee })
			);
		}
	},
	employee(frm) {
		frm.trigger("take_present_terms");
	},
	async take_present_terms(frm) {
		if (!frm.doc.employee || !frm.is_new()) return;
		const employee = frm.doc.employee;
		const { message: present } = await frappe.call(
			"iranian_erpnext_hr.iranian_erpnext_hr.doctype.personnel_order.personnel_order.present_terms",
			{ employee, day: frm.doc.effective_from }
		);
		if (frm.doc.employee !== employee) return;
		const { items, employed, suspended, ...values } = present;
		if (!employed) values.kind = "Hire";
		if (suspended) values.kind = "Return to Work";
		await frm.set_value(values);
		frm.clear_table("items");
		items.forEach((row) => frm.add_child("items", row));
		frm.refresh_field("items");
	},
});
