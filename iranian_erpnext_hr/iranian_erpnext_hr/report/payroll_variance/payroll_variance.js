frappe.query_reports["Payroll Variance"] = {
	filters: [
		{
			fieldname: "payroll_month",
			label: __("Payroll Month"),
			fieldtype: "Link",
			options: "Payroll Month",
			reqd: 1,
		},
		{ fieldname: "site", label: __("Work Site"), fieldtype: "Link", options: "Payroll Site" },
		{ fieldname: "limit", label: __("Difference Above (%)"), fieldtype: "Int", default: 10 },
		{ fieldname: "everybody", label: __("Also Without Remarks"), fieldtype: "Check" },
		{
			fieldname: "review",
			label: __("Mark"),
			fieldtype: "Select",
			options: ["", "Not Marked", "Checked", "Questioned"].map((value) => ({ value, label: __(value) })),
		},
	],
	get_datatable_options: (options) => ({ ...options, checkboxColumn: true }),
	onload(report) {
		if (!frappe.model.can_write("Payroll Month")) return;
		const mark = async (review, note) => {
			const rows = report.datatable ? report.datatable.rowmanager.getCheckedRows() : [];
			const records = rows.map((index) => report.data[index]?.record).filter(Boolean);
			if (!records.length) {
				frappe.msgprint(__("Choose people whose salary slip is not approved yet."));
				return;
			}
			const { message: count } = await frappe.call({
				method: "iranian_erpnext_hr.records.review.mark",
				type: "POST",
				args: { records, review, note },
				freeze: true,
			});
			frappe.show_alert(__("{0} slips were marked.", [count]));
			// the ticks outlive a refresh, and the next mark would take these people along
			report.datatable.rowmanager.checkAll(false);
			report.refresh();
		};
		const group = __("Mark");
		report.page.add_inner_button(__("Checked"), () => mark("Checked"), group);
		report.page.add_inner_button(
			__("Questioned"),
			() =>
				frappe.prompt(
					{ fieldname: "note", fieldtype: "Small Text", label: __("What Is Still Open"), reqd: 1 },
					({ note }) => mark("Questioned", note),
					__("Questioned")
				),
			group
		);
		report.page.add_inner_button(__("No Mark"), () => mark(null), group);
	},
};
