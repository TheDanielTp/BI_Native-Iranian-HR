from iranian_erpnext_hr.setup import custom_fields, permissions


def after_install():
	custom_fields.ensure()
	permissions.setup()


def after_migrate():
	custom_fields.ensure()
	permissions.protect_self_service()
