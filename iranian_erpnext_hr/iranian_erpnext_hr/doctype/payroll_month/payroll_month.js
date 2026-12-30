const METHODS = "iranian_erpnext_hr.iranian_erpnext_hr.doctype.payroll_month.payroll_month.";
const IN_WORK = ["Inputs Approved", "Calculated"];

frappe.ui.form.on("Payroll Month", {
	async refresh(frm) {
		if (frm.is_new()) return;
		frm.disable_save();
		const name = frm.doc.name;
		const { message: state } = await frappe.call(METHODS + "get_checklist", { name });
		if (frm.doc.name !== name) return; // another month was opened meanwhile
		show_checklist(frm, state);
		if (state.running) {
			frm.dashboard.set_headline(__("The month is being worked on in the background."), "blue");
			return;
		}
		if (state.locked) {
			// accounting has locked the month end; posting it needs a reason (design 15.4, I1)
			frm.dashboard.set_headline(
				__("{0} The posting of this month needs a reason from the role that may change locked periods.", [
					frappe.utils.escape_html(state.locked),
				]),
				"orange"
			);
		}
		if (frm.doc.needs_recalculation) {
			frm.dashboard.set_headline(__("Something changed after the month was approved."), "orange");
		}
		frm.clear_custom_buttons();
		add_steps(frm, state);
		add_views(frm);
	},
});

function add_steps(frm, state) {
	const { status } = frm.doc;
	const may_approve = frappe.model.can_submit("Salary Slip");
	const step = (label, method, question) =>
		frm.page.set_primary_action(label, () =>
			question ? frappe.confirm(question, () => work(frm, method)) : work(frm, method)
		);
	frm.page.clear_primary_action();
	if (frm.perm[0].write) {
		if (status === "Open") step(__("Approve Inputs"), "approve_inputs");
		if (status === "Inputs Approved") step(__("Calculate"), "calculate");
		if (status === "Calculated") {
			frm.add_custom_button(__("Calculate"), () => work(frm, "calculate"));
			if (may_approve) {
				step(
					__("Approve"),
					"approve",
					[
						state.questioned && __("{0} slips have an open question.", [state.questioned]),
						__("Submit {0} salary slips? The employees can see them from now on.", [frm.doc.number_of_slips]),
					]
						.filter(Boolean)
						.join("<br>")
				);
			}
		}
		if (IN_WORK.includes(status)) {
			frm.add_custom_button(__("Calculate Everybody Again"), () => work(frm, "calculate", { everybody: true }));
		}
		if (may_approve && status === (state.trial ? "Approved" : "Filed")) {
			step(__("Close"), "close", __("A closed month never opens again. Close it?"));
		}
		if (IN_WORK.includes(status) || (status === "Approved" && may_approve)) {
			frm.add_custom_button(__("Send Back"), () => ask_reason(frm));
		}
	}
	if (frm.doc.needs_recalculation && state.payment_month && frappe.model.can_create("Payroll Recalculation")) {
		frm.add_custom_button(__("Recalculate"), () => recalculate(frm, state.payment_month));
	}
	if (state.is_last && status !== "Open" && frappe.model.can_create("Payroll Month")) {
		frm.add_custom_button(__("Open Next Month"), async () => {
			const { message: name } = await frappe.call({
				method: METHODS + "open_next",
				type: "POST",
				args: { name: frm.doc.name },
			});
			frappe.set_route("Form", "Payroll Month", name);
		});
	}
}

async function work(frm, method, args = {}) {
	const { message: in_background } = await frappe.call({
		method: METHODS + method,
		type: "POST",
		args: { name: frm.doc.name, ...args },
		freeze: true,
		freeze_message: __("Working"),
	});
	if (in_background) frappe.show_alert(__("Many people: it is done in the background."));
	frm.reload_doc();
}

function ask_reason(frm) {
	const question = { fieldname: "reason", fieldtype: "Small Text", label: __("Reason"), reqd: 1 };
	if (frm.doc.status === "Approved") {
		question.description = __("The salary slips are cancelled, and the employees no longer see them.");
	}
	frappe.prompt(question, ({ reason }) => work(frm, "send_back", { reason }), __("Send Back"));
}

function recalculate(frm, payment_month) {
	frappe.model.with_doctype("Payroll Recalculation", () => {
		const doc = frappe.model.get_new_doc("Payroll Recalculation");
		Object.assign(doc, { company: frm.doc.company, payment_month });
		frappe.model.add_child(doc, "months").payroll_month = frm.doc.name;
		frappe.set_route("Form", doc.doctype, doc.name);
	});
}

function add_views(frm) {
	if (!frm.doc.number_of_slips) return;
	const view = __("Reports");
	for (const report of ["Payroll Register", "Payroll Variance", "Payroll Deductions"]) {
		frm.add_custom_button(
			__(report),
			() => frappe.set_route("query-report", report, { payroll_month: frm.doc.name }),
			view
		);
	}
}

function show_checklist(frm, { rows }) {
	const text = (value) => frappe.utils.escape_html(value || "");
	const mark = (done) =>
		done === null || done === undefined
			? `<span class="indicator-pill gray">${__("Not Needed")}</span>`
			: done
			? `<span class="indicator-pill green">${__("Done")}</span>`
			: `<span class="indicator-pill orange">${__("Open")}</span>`;
	const $table = $(`<table class="table table-bordered"><tbody>${rows
		.map(
			(row, index) => `<tr>
				<td style="width: 15%">${mark(row.done)}</td>
				<td style="width: 35%">${
					row.doctype ? `<a href="#" data-row="${index}">${text(row.label)}</a>` : text(row.label)
				}</td>
				<td>${text(row.detail)}</td>
			</tr>`
		)
		.join("")}</tbody></table>`);
	$table.on("click", "a[data-row]", (event) => {
		event.preventDefault();
		const row = rows[event.currentTarget.dataset.row];
		frappe.set_route("List", row.doctype, "List", row.filters);
	});
	frm.get_field("checklist").$wrapper.empty().append($table);
}
