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
	},
});
