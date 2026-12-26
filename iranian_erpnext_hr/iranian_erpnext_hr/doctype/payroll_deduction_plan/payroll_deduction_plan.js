frappe.ui.form.on("Payroll Deduction Plan", {
	setup(frm) {
		frm.set_query("deduction_type", () => ({ filters: { company: frm.doc.company, disabled: 0 } }));
	},
	refresh(frm) {
		const balance = frm.doc.__onload?.balance;
		frm.get_field("balance").$wrapper.html(
			balance === undefined
				? ""
				: `<label class="control-label">${__("Balance after the Approved Months")}</label>
					<div class="like-disabled-input">${format_currency(balance, "IRR")}</div>`
		);
		frm.trigger("show_step");
		if (
			frm.doc.docstatus === 0 &&
			!frm.is_new() &&
			frm.doc.status !== "Rejected" &&
			frappe.model.can_submit("Payroll Deduction Plan")
		) {
			frm.add_custom_button(__("Reject"), () =>
				frappe.prompt(
					{ fieldname: "reason", fieldtype: "Small Text", label: __("Why"), reqd: 1 },
					async ({ reason }) => {
						await frm.call("reject", { reason });
						frm.reload_doc();
					},
					__("Reject the Request"),
					__("Reject")
				)
			);
		}
	},
	show_step(frm) {
		// what has to happen next
		if (frm.doc.status === "Rejected") {
			// it cannot be submitted as it is: a change brings the Save button back
			frm.dashboard.clear_headline();
			if (!frm.is_dirty()) frm.page.clear_primary_action();
			frm.set_intro(__("This request was rejected. Change it and save it to ask again."), "red");
		} else if (frm.doc.docstatus === 1 && frm.doc.status === "Waiting for Payment") {
			frm.set_intro(
				__("Nothing is deducted yet. Enter the day the loan was paid in the field Loan Paid On."),
				"orange"
			);
		} else {
			frm.set_intro("");
		}
	},
	async deduction_type(frm) {
		// so that the day of payment can be entered before the first save; saving decides
		const type = frm.doc.deduction_type;
		if (!type) return frm.set_value("waits_for_payment", 0);
		const { message } = await frappe.db.get_value("Payroll Deduction Type", type, [
			"kind",
			"waits_for_payment",
		]);
		if (frm.doc.deduction_type !== type) return;
		frm.set_value("waits_for_payment", message.kind === "Loan" ? message.waits_for_payment : 0);
	},
});
