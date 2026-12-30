(() => {
	const choices = (values) => values.map((value) => ({ value, label: __(value) }));
	const dimensions = [
		"Employee",
		"Work Site",
		"Cost Center",
		"Project",
		"Pay Item",
		"Kind",
		"Paid in Month",
		"Belongs to Month",
	];
	const month = (fieldname, label, reqd) => ({
		fieldname,
		label,
		fieldtype: "Link",
		options: "Payroll Month",
		reqd,
		get_query: () => ({ filters: { company: frappe.query_report.get_filter_value("company") } }),
	});
	frappe.query_reports["Payroll Pivot"] = {
		filters: [
			{
				fieldname: "company",
				label: __("Company"),
				fieldtype: "Link",
				options: "Company",
				default: frappe.defaults.get_user_default("Company"),
				reqd: 1,
			},
			month("from_month", __("From Month"), 1),
			month("to_month", __("To Month"), 0),
			{
				fieldname: "group_by",
				label: __("Group By"),
				fieldtype: "Select",
				options: choices(dimensions),
				default: "Work Site",
				reqd: 1,
			},
			{ fieldname: "then_by", label: __("Then By"), fieldtype: "Select", options: choices(["", ...dimensions]) },
			{
				fieldname: "across",
				label: __("Across"),
				fieldtype: "Select",
				options: choices(["", ...dimensions]),
				default: "Pay Item",
			},
			{
				fieldname: "side",
				label: __("Kind"),
				fieldtype: "Select",
				options: choices(["", "Earnings", "Deductions", "Employer", "Cost"]),
				default: "Earnings",
			},
			{
				fieldname: "value",
				label: __("Value"),
				fieldtype: "Select",
				options: choices(["Amount", "Insurable", "Taxable"]),
				default: "Amount",
				reqd: 1,
			},
			{ fieldname: "salary_component", label: __("Pay Item"), fieldtype: "Link", options: "Salary Component" },
			{ fieldname: "site", label: __("Work Site"), fieldtype: "Link", options: "Payroll Site" },
			{ fieldname: "without_settlements", label: __("Without Settlements"), fieldtype: "Check" },
		],
	};
})();
