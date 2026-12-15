frappe.ui.form.on("Disciplinary Record", {
	setup(frm) {
		frm.set_query("employee", () => ({ filters: { status: ["!=", "Left"] } }));
	},
});
