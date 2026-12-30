const BULK = "iranian_erpnext_hr.settlement.bulk.";

frappe.listview_settings["Employee Settlement"] = {
	onload(listview) {
		if (!frappe.model.can_create("Employee Settlement")) return;
		const start = async (method, args) => {
			const { message: in_background } = await frappe.call({
				method: BULK + method,
				type: "POST",
				args,
				freeze: true,
				freeze_message: __("Working"),
			});
			if (in_background) frappe.show_alert(__("Many people: it is done in the background."));
			listview.refresh();
		};
		listview.page.add_inner_button(__("Yearly Settlements"), () =>
			frappe.prompt(
				[
					{
						fieldname: "company",
						fieldtype: "Link",
						options: "Company",
						label: __("Company"),
						default: frappe.defaults.get_user_default("Company"),
						reqd: 1,
					},
					{
						fieldname: "settlement_date",
						fieldtype: "Date",
						label: __("Date"),
						reqd: 1,
						description: __("A draft is made for everybody who is employed on this day and has none for it yet."),
					},
				],
				(values) => start("start_yearly", values),
				__("Yearly Settlements"),
				__("Create")
			)
		);
		listview.page.add_actions_menu_item(__("Change the Eid Days"), () => {
			const names = listview.get_checked_items(true);
			frappe.prompt(
				[
					{
						fieldname: "change",
						fieldtype: "Select",
						label: __("Change of the Eid Days"),
						options: ["Increase by", "Decrease by", "Replace with"].map((value) => ({
							value,
							label: __(value),
						})),
						reqd: 1,
					},
					{ fieldname: "days", fieldtype: "Float", label: __("Days") },
					{ fieldname: "reason", fieldtype: "Small Text", label: __("Reason of the Change"), reqd: 1 },
				],
				(values) => start("start_eid_change", { names, ...values }),
				__("Change the Eid Days of {0} Settlements", [names.length]),
				__("Calculate")
			);
		});
	},
};
