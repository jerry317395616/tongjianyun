import frappe


def after_install():
	set_chinese_locale_defaults()
	# Stock weights in kg must retain grams when no site preference exists.
	if not frappe.db.get_single_value("System Settings", "float_precision"):
		frappe.db.set_single_value("System Settings", "float_precision", "3")
		frappe.clear_cache(doctype="System Settings")
	ensure_flow_tools()
	ensure_education_workspace()
	ensure_healthcare_workspace()
	ensure_slides_integration()
	ensure_video_integration()
	sync_translation_overrides()
	install_translation_bundle()
	ensure_dingtalk_employee_field()


def after_migrate():
	ensure_flow_tools()
	ensure_education_workspace()
	ensure_healthcare_workspace()
	ensure_slides_integration()
	ensure_video_integration()
	ensure_runtime_config()
	sync_translation_overrides()
	install_translation_bundle()
	ensure_dingtalk_employee_field()


def after_app_install(app_name):
	if app_name == "wiki":
		install_translation_bundle()


def set_chinese_locale_defaults():
	"""Make a newly installed site use the packaged Chinese catalog."""
	frappe.db.set_single_value("System Settings", "language", "zh")
	if frappe.db.exists("User", "Administrator"):
		frappe.db.set_value(
			"User",
			"Administrator",
			"language",
			"zh",
			update_modified=False,
		)


def sync_translation_overrides():
	from tongjianyun.translation_overrides import sync_translation_overrides as sync

	return sync()


def install_translation_bundle():
	from tongjianyun.translation_bundle import install_translation_bundle as install

	return install()


def ensure_desktop_app_labels():
	from tongjianyun.desktop_i18n import ensure_desktop_app_labels as ensure

	return ensure()


def ensure_runtime_config():
	from tongjianyun.runtime_config import ensure_web_request_timeout

	ensure_web_request_timeout()


def ensure_flow_tools():
	from tongjianyun.setup.flow_tools import ensure_frappe_document_tool

	ensure_frappe_document_tool()


def ensure_education_workspace():
	from tongjianyun.setup.education_workspace import ensure_education_workspace as ensure

	return ensure()


def ensure_healthcare_workspace():
	from tongjianyun.setup.healthcare_workspace import ensure_healthcare_workspace as ensure

	return ensure()


def ensure_slides_integration():
	from tongjianyun.setup.slides_integration import ensure_deal_presentation_field

	return ensure_deal_presentation_field()


def ensure_video_integration():
	from tongjianyun.setup.video_integration import ensure_deal_video_field

	return ensure_deal_video_field()



def ensure_dingtalk_employee_field():
	from tongjianyun.dingtalk_attendance import ensure_dingtalk_employee_field as ensure

	return ensure()
