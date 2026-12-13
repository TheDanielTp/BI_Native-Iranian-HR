frappe.query_reports["Proposed and Entered Work"] = {
	filters: [
		{
			fieldname: "payroll_month",
			label: __("Payroll Month"),
			// a pick list, not a link: the HR roles may pick a month without opening it
			fieldtype: "Autocomplete",
			get_query: () => ({ query: "iranian_erpnext_hr.attendance.propose.payroll_months" }),
			reqd: 1,
		},
		{ fieldname: "site", label: __("Site"), fieldtype: "Link", options: "Payroll Site" },
	],
};
