// A Salary Slip of Iranian payroll is made by its Payroll Month. The form shows it, and explains every amount.
frappe.ui.form.on("Salary Slip", {
	refresh(frm) {
		const month = frm.doc.__onload?.payroll_month;
		if (!month) return;
		frm.clear_custom_buttons();
		frm.disable_form();
		// HRMS offers Submit and Cancel; the server would refuse them
		frm.page.clear_primary_action();
		frm.page.clear_secondary_action();
		if (frm.doc.ir_outdated) {
			frm.dashboard.set_headline(__("Something changed after this salary slip was calculated."), "orange");
		}
		frm.add_custom_button(__("Explain"), () => explain(frm));
		if (frappe.model.can_read("Payroll Month")) {
			frm.add_custom_button(__("Payroll Month"), () => frappe.set_route("Form", "Payroll Month", month));
		}
	},
});

async function explain(frm) {
	const { message: found } = await frappe.call(
		"iranian_erpnext_hr.iranian_erpnext_hr.doctype.payroll_calculation_record.payroll_calculation_record.explain",
		{ salary_slip: frm.doc.name }
	);
	const text = (value) => frappe.utils.escape_html(value || "");
	const rows = found.lines.map(
		(line) => `<tr>
			<td>${text(line.side)}</td>
			<td>${text(line.item)}</td>
			<td class="text-right">${format_currency(line.amount, frm.doc.currency)}</td>
			<td>${text(line.explanation)}</td>
		</tr>`
	);
	const notes = found.notes.map((note) => `<li>${text(note)}</li>`);
	new frappe.ui.Dialog({
		title: __("How {0} Was Calculated", [frm.doc.employee_name]),
		size: "extra-large",
		fields: [
			{
				fieldtype: "HTML",
				options: `<table class="table table-bordered">
					<thead><tr>
						<th>${__("Side")}</th><th>${__("Pay Item")}</th>
						<th class="text-right">${__("Amount")}</th><th>${__("Calculation")}</th>
					</tr></thead>
					<tbody>${rows.join("")}</tbody>
				</table>${notes.length ? `<ul>${notes.join("")}</ul>` : ""}`,
			},
		],
	}).show();
}
