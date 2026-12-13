frappe.query_reports["Unpaid Wages"] = {
	filters: [
		{
			fieldname: "company",
			label: __("Company"),
			fieldtype: "Link",
			options: "Company",
			reqd: 1,
			default: frappe.defaults.get_user_default("Company"),
		},
		{ fieldname: "payroll_month", label: __("Payroll Month"), fieldtype: "Link", options: "Payroll Month" },
		{ fieldname: "employee", label: __("Employee"), fieldtype: "Link", options: "Employee" },
		{ fieldname: "only_owed", label: __("Only What Is Owed"), fieldtype: "Check", default: 1 },
	],
};
