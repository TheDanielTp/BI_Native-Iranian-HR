frappe.ui.form.on("Personnel Import", {
	refresh(frm) {
		frm.add_custom_button(__("Download Template"), () =>
			open_url_post(frappe.request.url, {
				cmd: "iranian_erpnext_hr.iranian_erpnext_hr.doctype.personnel_import.personnel_import.template",
			})
		);
		if (frm.is_new() || !frm.doc.file || ["Running", "Imported"].includes(frm.doc.status)) return;
		const start = async (save) => {
			if (frm.is_dirty()) await frm.save();
			await frm.call("start", { save });
			frm.reload_doc();
		};
		if (frm.doc.status === "Checked") {
			frm.page.set_primary_action(__("Import"), () =>
				frappe.confirm(__("Save and submit everything in the file?"), () => start(true))
			);
		} else {
			frm.add_custom_button(__("Check File"), () => start(false)).addClass("btn-primary");
		}
	},
});
