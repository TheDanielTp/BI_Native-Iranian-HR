### Iranian ERPNext HR

Iranian HR and payroll for ERPNext and Frappe HR

The design is in the `rahparvaz` app: `docs/hr_payroll_design.md`. Built so far are its slices 0 to 6: the connection to Frappe HR,
the roles and permissions, the legal parameters, the payroll policy of a company, the calculation, the personnel side (file, contracts,
personnel orders, group orders, headcount, holidays, Excel import), and the monthly run (work summaries, single amounts, deduction
plans, opening balances, the Payroll Month with its steps and locks, salary slips with a stored calculation, recalculation of closed
months, the payroll register, variance and deductions reports, and the Persian payslip), and accounting (account sets, the posting of
a month with a check before it, payments of wages in parts, advances, remittances to the social security organization, the tax office
and other payees, and the reports of cost by site and unpaid wages), and the statutory side (insurance and tax lists with their supplementary and
correction lists, filing a month, settlements at termination, yearly and for past years, provisions for Eid, severance and leave,
the statutory check and the group headcount and cost report), and leave and attendance (the yearly leave of a Jalali year, hourly
leave, mission orders, overtime requests, check-ins from attendance devices, and the work summary proposed from all of them). The
files for the authorities are not made yet: their formats are not known (D7).

Installing the app changes permissions for the whole site: HR User no longer sees pay, HR Manager sees personnel orders but no salary
slips, the payroll roles need a user permission for their company, and the pay reports of Frappe HR are closed.

| Package | Content |
|---|---|
| `engine` | The calculation: one person's month in, amounts with their explanation out. Plain Python without Frappe |
| `snapshot` | From the documents to what the engine needs: which version applies, what it says, and translated messages |
| `personnel` | Which contract and order apply on a day, raises and seniority steps, headcount, reminders, Excel import, prints |
| `inputs` | What a month is calculated from: work summaries, single amounts, deduction plans, and filling them in with Excel |
| `payroll` | Jalali months, the Payroll Month and its steps, the locks, and the recalculation of earlier months |
| `records` | The stored calculations, and what later months, reports and payslips read from them |
| `hrms_adapter` | The extensions of Salary Slip and Payroll Entry, and the check that they fit the installed Frappe HR |
| `posting` | Accounts of the account sets, the vouchers of a month, what is still owed, and the vouchers' link to their document |
| `filing` | The insurance and tax lists built from the records, and the month's move to Filed |
| `settlement` | A person's case at a settlement, its calculation, yearly settlements in bulk, and provisions |
| `attendance` | The Jalali year of leave, hourly leave in the balance, one day against its shift, device files, and the proposed work summary |
| `setup`, `access.py` | Roles, permissions, and who sees which records |
| `problems.py` | Trying something that may be refused, and keeping the reason, for lists of problems |

### Tests

Run them on a site without real data:

```bash
bench --site $TEST_SITE run-tests --app iranian_erpnext_hr
```

The calculation needs no site. Its worked cases are in `iranian_erpnext_hr/tests/cases`, each with the working of its amounts:

```bash
python -m unittest iranian_erpnext_hr.tests.test_engine_cases iranian_erpnext_hr.tests.test_engine_result iranian_erpnext_hr.tests.test_engine_parts iranian_erpnext_hr.tests.test_engine_settlement
```

The clock of a day needs no site either: `TestDay` in `iranian_erpnext_hr/tests/test_attendance.py`.

### Installation

You can install this app using the [bench](https://github.com/frappe/bench) CLI:

```bash
cd $PATH_TO_YOUR_BENCH
# erpnext, hrms and rahparvaz must be on the bench first
bench get-app $URL_OF_THIS_REPO --branch version-16
bench install-app iranian_erpnext_hr
```

### Contributing

This app uses `pre-commit` for code formatting and linting. Please [install pre-commit](https://pre-commit.com/#installation) and enable it for this repository:

```bash
cd apps/iranian_erpnext_hr
pre-commit install
```

Pre-commit is configured to use the following tools for checking and formatting your code:

- ruff
- eslint
- prettier
- pyupgrade

### License

mit
