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
		if (frm.doc.docstatus === 1 && frm.doc.kind === "End" && frappe.model.can_create("Employee Separation")) {
			frm.add_custom_button(__("Exit Tasks"), () =>
				frappe.new_doc("Employee Separation", {
					employee: frm.doc.employee,
					company: frm.doc.company,
					boarding_begins_on: frm.doc.last_day,
				})
			);
		}
		frm.trigger("show_missing_policy");
	},
	kind(frm) {
		frm.trigger("show_missing_policy");
	},
	company(frm) {
		frm.trigger("show_missing_policy");
	},
	effective_from(frm) {
		frm.trigger("show_missing_policy");
	},
	issued_on(frm) {
		frm.trigger("show_missing_policy");
	},
	async show_missing_policy(frm) {
		// the pay items come from the company's policy; without one the item list is empty, so say why, to those who can
		// write an order and on the kinds that have pay items
		const { doc } = frm;
		const asks = () =>
			doc.docstatus === 0 &&
			doc.company &&
			!["End", "Suspension"].includes(doc.kind) &&
			frappe.model.can_create("Personnel Order");
		const day = () => doc.effective_from || doc.issued_on;
		if (!asks()) return frm.set_intro("");
		const [company, asked_day] = [doc.company, day()];
		const { message } = await frappe.call(
			"iranian_erpnext_hr.iranian_erpnext_hr.doctype.personnel_order.personnel_order.missing_policy",
			{ company, day: asked_day }
		);
		// the form may have moved on while the server answered
		if (frm.doc !== doc || !asks() || doc.company !== company || day() !== asked_day) return;
		frm.set_intro(message || "", message ? "orange" : undefined);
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
