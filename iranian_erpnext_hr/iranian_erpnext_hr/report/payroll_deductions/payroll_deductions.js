frappe.query_reports["Payroll Deductions"] = {
	filters: [
		{
			fieldname: "payroll_month",
			label: __("Payroll Month"),
			fieldtype: "Link",
			options: "Payroll Month",
			reqd: 1,
		},
		{
			fieldname: "deduction_type",
			label: __("Type of Deduction"),
			fieldtype: "Link",
			options: "Payroll Deduction Type",
		},
		{ fieldname: "payee", label: __("Payee"), fieldtype: "Link", options: "Supplier" },
	],
};
