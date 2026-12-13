frappe.query_reports["Payroll Register"] = {
	filters: [
		{
			fieldname: "payroll_month",
			label: __("Payroll Month"),
			fieldtype: "Link",
			options: "Payroll Month",
			reqd: 1,
		},
		{ fieldname: "site", label: __("Work Site"), fieldtype: "Link", options: "Payroll Site" },
	],
};
