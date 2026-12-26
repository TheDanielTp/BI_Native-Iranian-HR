frappe.ui.form.on("Employment Guarantee", {
	setup(frm) {
		frm.set_query("contract", () => ({ filters: { employee: frm.doc.employee, docstatus: 1 } }));
	},
	refresh(frm) {
		if (frm.doc.docstatus !== 1) return;
		const may_submit = frm.perm[0].submit;
		if (frm.doc.status === "Held" && may_submit) {
			frm.add_custom_button(__("Given Back"), () => frm.events.release(frm, "Given Back"));
			frm.add_custom_button(__("Collected"), () => frm.events.release(frm, "Collected"));
		}
		if (["Given Back", "Collected"].includes(frm.doc.status) && may_submit) {
			frm.add_custom_button(__("Still Held"), async () => {
				await frm.call({ doc: frm.doc, method: "take_back", freeze: true });
				frm.reload_doc();
			});
		}
		if (frappe.model.can_create("Journal Entry")) {
			frm.add_custom_button(__("Memorandum Voucher"), async () => {
				const { message: name } = await frm.call({ doc: frm.doc, method: "make_voucher", freeze: true });
				if (name) frappe.set_route("Form", "Journal Entry", name);
			});
		}
	},
	release(frm, status) {
		frappe.prompt(
			[
				{
					fieldname: "day",
					fieldtype: "Date",
					label: __("Date"),
					reqd: 1,
					default: frappe.datetime.get_today(),
				},
				{
					fieldname: "note",
					fieldtype: "Small Text",
					label: status === "Collected" ? __("Why It Was Collected") : __("To Whom"),
					reqd: status === "Collected" ? 1 : 0,
				},
			],
			async ({ day, note }) => {
				await frm.call({ doc: frm.doc, method: "release", args: { status, day, note }, freeze: true });
				frm.reload_doc();
			},
			__(status),
			__("Save")
		);
	},
});
