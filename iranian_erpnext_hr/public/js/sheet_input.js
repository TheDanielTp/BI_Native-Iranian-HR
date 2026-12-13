// Filling in the rows of a monthly input with Excel: download the rows, change them, and see what the file would change.
frappe.provide("iranian_payroll");

iranian_payroll.add_sheet_buttons = (frm) => {
	const group = __("Excel");
	if (frm.is_new()) return;
	frm.add_custom_button(
		__("Download"),
		() =>
			open_url_post("/api/method/run_doc_method", {
				dt: frm.doctype,
				dn: frm.doc.name,
				method: "download_rows",
			}),
		group
	);
	if (frm.doc.docstatus !== 0 || !frm.perm[0].write) return;
	frm.add_custom_button(
		__("Upload"),
		async () => {
			if (frm.is_dirty()) await frm.save();
			new frappe.ui.FileUploader({
				doctype: frm.doctype,
				docname: frm.doc.name,
				allow_multiple: false,
				allow_web_link: false,
				allow_google_drive: false,
				restrictions: { allowed_file_types: [".xlsx"] },
				on_success: (file) => check(frm, file.file_url),
			});
		},
		group
	);

	const SHOWN = 100;
	async function check(frm, file_url) {
		const { message: changes } = await frm.call("read_rows", { file_url, save: false });
		if (!changes.length) {
			frappe.msgprint(__("The file changes nothing."));
			return;
		}
		const list = changes.slice(0, SHOWN).map((text) => `<li>${frappe.utils.escape_html(text)}</li>`);
		if (changes.length > SHOWN) list.push(`<li>${__("and {0} more", [changes.length - SHOWN])}</li>`);
		frappe.confirm(`${__("The file changes {0} rows:", [changes.length])}<ul>${list.join("")}</ul>`, async () => {
			await frm.call("read_rows", { file_url, save: true });
			frm.reload_doc();
		});
	}
};
