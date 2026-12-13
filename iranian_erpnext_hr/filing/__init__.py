"""The insurance and tax lists of a month (design 10). A list is a snapshot of calculation records: once submitted it
keeps its rows, also if a record is corrected later; a correction goes to a supplementary list."""

INSURANCE_LIST, TAX_LIST = "Insurance List", "Salary Tax List"
MAIN, SUPPLEMENTARY, CORRECTION = "Main", "Supplementary", "Correction"
DRAFT, CHECKED, ACCEPTED, PAID = "Draft", "Checked", "Accepted", "Paid"
FILED_STATES = (ACCEPTED, PAID)
