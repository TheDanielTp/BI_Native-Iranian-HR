frappe.pages["self-service"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({ parent: wrapper, title: __("My Pay and Leave"), single_column: true });
	const body = $('<div class="self-service"></div>').appendTo(page.main);
	const STATES = { 0: __("Draft"), 1: __("Submitted"), 2: __("Cancelled") };
	const esc = (value) => frappe.utils.escape_html(value == null ? "" : String(value));

	const table = (title, rows, columns, actions = "") => {
		const head = columns.map(([label]) => `<th>${esc(__(label))}</th>`).join("");
		const lines = rows.length
			? rows
					.map(
						(row) =>
							`<tr>${columns.map(([, value]) => `<td>${value(row)}</td>`).join("")}</tr>`
					)
					.join("")
			: `<tr><td colspan="${columns.length}" class="text-muted">${esc(__("Nothing yet."))}</td></tr>`;
		return `<div class="frappe-card" style="margin-bottom: var(--margin-lg)">
			<div class="flex justify-between align-center" style="margin-bottom: var(--margin-sm)">
				<h5 style="margin: 0">${esc(__(title))}</h5><div>${actions}</div></div>
			<table class="table table-bordered table-sm" style="margin: 0"><thead><tr>${head}</tr></thead>
			<tbody>${lines}</tbody></table></div>`;
	};
	const link = (doctype, name, text) =>
		`<a href="/app/${frappe.router.slug(doctype)}/${encodeURIComponent(name)}">${esc(text || name)}</a>`;
	const button = (label, doctype) =>
		`<button class="btn btn-xs btn-default" data-new="${esc(doctype)}">${esc(__(label))}</button>`;

	const render = (data) => {
		const money = (value) => esc(format_currency(value || 0, data.currency));
		const state = (row) => esc(STATES[row.docstatus]);
		const person = data.employee;
		body.html(`
			<p class="text-muted" style="padding: 0 16px; margin: var(--margin-md) 0">${esc(person.employee_name)} · ${esc(person.designation || "")} · ${esc(person.company)}
			${person.iban ? ` · ${esc(__("Sheba"))} ${esc(person.iban)}` : ""} · ${esc(data.today)}</p>
			${table("Payslips", data.slips, [
				["Month", (row) => esc(row.month)],
				["Net Pay", (row) => money(row.net_pay)],
				[
					"Payslip",
					(row) =>
						`<a target="_blank" href="/printview?doctype=Salary%20Slip&name=${encodeURIComponent(row.name)}&format=Payslip%20Persian">${esc(__("Print"))}</a>`,
				],
			])}
			${table(
				"Leave",
				data.leaves,
				[
					["Leave Type", (row) => link("Leave Application", row.name, __(row.leave_type))],
					["From", (row) => esc(row.from_date)],
					["To", (row) => esc(row.to_date)],
					["Days", (row) => esc(row.total_leave_days)],
					["Status", (row) => esc(__(row.status))],
				],
				`${data.leave_balance == null ? "" : `<span class="text-muted">${esc(__("Yearly leave left: {0} days", [data.leave_balance]))}</span> `}${button("New Leave", "Leave Application")}`
			)}
			${table(
				"Hourly Leave",
				data.hourly,
				[
					["Date", (row) => link("Hourly Leave", row.name, row.leave_date)],
					["From", (row) => esc(row.from_time)],
					["To", (row) => esc(row.to_time)],
					["Status", state],
				],
				button("New Hourly Leave", "Hourly Leave")
			)}
			${table(
				"Missions",
				data.missions,
				[
					["Destination", (row) => link("Mission Order", row.name, row.destination)],
					["From", (row) => esc(row.from_date)],
					["To", (row) => esc(row.to_date)],
					["Days", (row) => esc(row.days)],
					["Status", state],
				],
				button("New Mission", "Mission Order")
			)}
			${table("Loans and Deductions", data.loans, [
				["Type of Deduction", (row) => link("Payroll Deduction Plan", row.name, row.deduction_type)],
				["Total", (row) => (row.total ? money(row.total) : "")],
				["Balance", (row) => (row.total ? money(row.balance) : "")],
				["Status", (row) => esc(__(row.status, null, "Payroll Deduction Plan"))],
			])}
			${table(
				"Change Requests",
				data.requests,
				[
					["Requested On", (row) => link("Employee Change Request", row.name, row.requested_on)],
					["Status", (row) => esc(__(row.status, null, "Employee Change Request"))],
				],
				button("New Change Request", "Employee Change Request")
			)}`);
		body.find("[data-new]").on("click", (event) =>
			frappe.new_doc($(event.currentTarget).attr("data-new"), { employee: person.name })
		);
	};

	page.set_secondary_action(__("Refresh"), () => load());
	const load = () =>
		frappe
			.call("iranian_erpnext_hr.personnel.self_service.overview")
			.then(({ message }) => render(message));
	load();
};

frappe.pages["self-service"].on_page_show = function (wrapper) {
	// a request or a leave made from the page is listed when the user comes back
	$(wrapper).find(".page-actions .btn-secondary").trigger("click");
};
