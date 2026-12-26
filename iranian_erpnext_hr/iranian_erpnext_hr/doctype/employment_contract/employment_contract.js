frappe.ui.form.on("Employment Contract", {
	setup(frm) {
		const of_company = () => ({ filters: { company: frm.doc.company } });
		frm.set_query("site", of_company);
		frm.set_query("department", of_company);
		frm.set_query("job_requisition", () => ({
			filters: { company: frm.doc.company, status: "Open & Approved" },
		}));
		frm.set_query("renews", () => ({ filters: { employee: frm.doc.employee, docstatus: 1 } }));
	},
	async employee(frm) {
		if (!frm.doc.employee || frm.doc.site) return;
		const { message: site } = await frappe.call(
			"iranian_erpnext_hr.iranian_erpnext_hr.doctype.employment_contract.employment_contract.default_site",
			{ employee: frm.doc.employee }
		);
		if (site && !frm.doc.site) frm.set_value("site", site);
	},
	refresh(frm) {
		if (frm.doc.docstatus !== 1) return;
		if (frappe.model.can_create("Employment Contract") && frm.doc.to_date) {
			frm.add_custom_button(__("Renew"), () =>
				frappe.model.open_mapped_doc({
					method: "iranian_erpnext_hr.iranian_erpnext_hr.doctype.employment_contract.employment_contract.make_renewal",
					frm,
				})
			);
		}
		if (frappe.model.can_create("Employment Guarantee")) {
			frm.add_custom_button(__("Employment Guarantee"), () =>
				frappe.new_doc("Employment Guarantee", { employee: frm.doc.employee, contract: frm.doc.name })
			);
		}
		if (frappe.model.can_create("Personnel Order")) {
			frm.add_custom_button(__("Personnel Order"), () =>
				frappe.new_doc("Personnel Order", { employee: frm.doc.employee })
			);
		}
	},
});
