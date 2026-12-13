frappe.query_reports["Contracts and Dates"] = {
	filters: [
		{
			fieldname: "company",
			label: __("Company"),
			fieldtype: "Link",
			options: "Company",
			default: frappe.defaults.get_user_default("Company"),
			reqd: 1,
		},
		{ fieldname: "days", label: __("Days Ahead"), fieldtype: "Int", default: 60 },
	],
};
