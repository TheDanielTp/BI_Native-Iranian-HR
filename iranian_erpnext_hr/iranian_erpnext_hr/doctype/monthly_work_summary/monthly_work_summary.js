frappe.ui.form.on("Monthly Work Summary", {
	setup(frm) {
		frm.set_query("payroll_month", () => ({
			filters: { status: frm.doc.correction ? ["in", ["Filed", "Closed"]] : "Open" },
		}));
		const of_company = () => ({ filters: { company: frm.doc.company } });
		frm.set_query("site", of_company);
		frm.set_query("employee", "rows", of_company);
	},
	refresh(frm) {
		if (frm.doc.docstatus === 0 && frm.perm[0].write) {
			frm.add_custom_button(__("List Employees"), async () => {
				if (!frm.doc.payroll_month || !frm.doc.site) {
					frappe.msgprint(__("Choose the month and the site first."));
					return;
				}
				await frm.call({ doc: frm.doc, method: "list_employees", freeze: true });
				frm.dirty();
				frm.refresh_fields();
			});
		}
		if (frm.doc.docstatus === 0 && frm.perm[0].write) {
			frm.add_custom_button(__("Propose from Attendance"), async () => {
				if (!frm.doc.payroll_month || !frm.doc.site) {
					frappe.msgprint(__("Choose the month and the site first."));
					return;
				}
				await frm.call({ doc: frm.doc, method: "propose", freeze: true });
				frm.dirty();
				frm.refresh_fields();
			});
		}
		if (frm.doc.docstatus === 1 && frm.doc.outdated && frm.perm[0].submit) {
			frm.dashboard.set_headline(
				__("{0} changed after this summary was submitted.", [frm.doc.outdated_by]),
				"orange"
			);
			frm.add_custom_button(__("Still Correct"), async () => {
				await frm.call({ doc: frm.doc, method: "still_correct" });
				frm.reload_doc();
			});
		}
		iranian_payroll.add_sheet_buttons(frm);
	},
	payroll_month: (frm) => frm.trigger("clear_rows"),
	site: (frm) => frm.trigger("clear_rows"),
	clear_rows(frm) {
		// the people and days were listed for another month or site
		if (!frm.doc.rows?.length) return;
		frm.clear_table("rows");
		frm.refresh_field("rows");
	},
});
