frappe.listview_settings["Employment Guarantee"] = {
	has_indicator_for_draft: false,
	get_indicator({ status }) {
		const colour = { Held: "blue", "Given Back": "green", Collected: "orange", Cancelled: "gray" }[status];
		return [__(status), colour, `status,=,${status}`];
	},
};
