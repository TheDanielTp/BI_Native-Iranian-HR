frappe.query_reports["Payroll Cost by Site"] = {
	filters: [
		{
			fieldname: "payroll_posting",
			label: __("Payroll Posting"),
			fieldtype: "Link",
			options: "Payroll Posting",
			reqd: 1,
		},
		{ fieldname: "site", label: __("Work Site"), fieldtype: "Link", options: "Payroll Site" },
	],
};
