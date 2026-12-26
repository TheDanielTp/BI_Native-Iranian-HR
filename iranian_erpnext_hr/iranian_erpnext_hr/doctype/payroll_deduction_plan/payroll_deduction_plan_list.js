frappe.listview_settings["Payroll Deduction Plan"] = {
	add_fields: ["status"],
	has_indicator_for_draft: true,
	has_indicator_for_cancelled: true,
	get_indicator(doc) {
		const color = {
			Requested: "orange",
			Rejected: "red",
			"Waiting for Payment": "blue",
			"Being Deducted": "green",
			Cancelled: "red",
		};
		return [__(doc.status, null, "Payroll Deduction Plan"), color[doc.status] || "gray", `status,=,${doc.status}`];
	},
};
