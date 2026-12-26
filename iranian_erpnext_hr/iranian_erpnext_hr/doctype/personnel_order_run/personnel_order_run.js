frappe.ui.form.on("Personnel Order Run", {
	setup(frm) {
		const of_company = () => ({ filters: { company: frm.doc.company } });
		["site", "department", "new_site", "new_department"].forEach((field) => frm.set_query(field, of_company));
		["new_site", "new_department"].forEach((field) => frm.set_query(field, "rows", of_company));
		frm.set_query("employee", "rows", of_company);
		frm.set_query("appraisal_cycle", of_company);
		frm.set_query("appraisal_scale", of_company);
	},
	refresh(frm) {
		frm.set_df_property("rows", "cannot_add_rows", true);
		frm.trigger("show_columns");
		if (frm.doc.docstatus !== 0 || !frm.perm[0].write) return;
		frm.add_custom_button(__("List Employees"), async () => {
			await frm.call({ doc: frm.doc, method: "get_employees", freeze: true });
			frm.dirty();
			frm.refresh_fields();
		});
	},
	purpose(frm) {
		frm.trigger("clear_rows");
		frm.trigger("show_columns");
	},
	show_columns(frm) {
		const { purpose, docstatus } = frm.doc;
		const grid = frm.fields_dict.rows.grid;
		grid.set_column_disp(["old_wage", "new_wage"], purpose === "Yearly Raise");
		grid.set_column_disp(["old_seniority", "new_seniority"], purpose !== "Transfer");
		grid.set_column_disp(["new_site", "new_department"], purpose === "Transfer");
		grid.set_column_disp(["new_order"], docstatus !== 0);
	},
	company: (frm) => frm.trigger("clear_rows"),
	effective_from: (frm) => frm.trigger("clear_rows"),
	appraisal_cycle: (frm) => frm.trigger("clear_rows"),
	appraisal_scale: (frm) => frm.trigger("clear_rows"),
	clear_rows(frm) {
		// the proposal was made for other people or another day
		if (!frm.doc.rows?.length) return;
		frm.clear_table("rows");
		frm.refresh_field("rows");
	},
});
