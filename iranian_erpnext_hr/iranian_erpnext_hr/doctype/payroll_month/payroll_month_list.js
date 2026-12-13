frappe.listview_settings["Payroll Month"] = {
	add_fields: ["status", "needs_recalculation"],
	has_indicator_for_draft: true,
	get_indicator(doc) {
		if (doc.needs_recalculation) {
			return [__("Needs Recalculation"), "orange", "needs_recalculation,=,1"];
		}
		const color = { Open: "orange", Closed: "gray", Approved: "green", Posted: "green", Filed: "green" };
		return [__(doc.status), color[doc.status] || "blue", `status,=,${doc.status}`];
	},
};
