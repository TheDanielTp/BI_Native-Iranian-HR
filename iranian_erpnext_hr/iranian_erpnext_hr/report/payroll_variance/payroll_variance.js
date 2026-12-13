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
	],
};
