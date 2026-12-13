frappe.ui.form.on("Insurance Contract Row", {
	setup(frm) {
		frm.set_query("project", () => ({ filters: { company: frm.doc.company } }));
	},
});
