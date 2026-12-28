"""ERP-backed meal reports and the standard recipe library."""
from tongjianyun.account_policy import DOCUMENTS as _POLICY_DOCUMENTS
from tongjianyun.tongjianyun_supervision.menu_catalog import DOCTYPES as _MENU_DOCTYPES
from tongjianyun.archive import LEGACY_DOCTYPES as _LEGACY_DOCTYPES
from tongjianyun.canteen_ops.common import MANAGED as _CANTEEN_DOCTYPES, PERMISSION_QUERIES as _CANTEEN_QUERIES
from tongjianyun.canteen_ops.meal_operations import TYPES as _MEAL_RECORDS
from tongjianyun.canteen_ops.navigation import GROUPS as _MEAL_GROUPS
from tongjianyun import core_service_hooks as _core
from tongjianyun.business_admin import SCHOOL_HAS_PERMISSION as _SCHOOL_HAS_PERMISSION, SCHOOL_QUERIES as _SCHOOL_QUERIES
from tongjianyun.business_admin_scope import HAS_PERMISSION as _NATIVE_HAS_PERMISSION, PERMISSION_QUERIES as _NATIVE_QUERIES

app_name = "tongjianyun"
app_title = "童健云"
app_publisher = "Local"
app_description = "幼儿园膳食、采购与食堂管理"
app_email = "admin@example.com"
app_license = "mit"
required_apps = ["erpnext"]
web_include_js = [
    "/assets/tongjianyun/js/password_setup.js",
    "/assets/tongjianyun/js/portal_logout.js?v=20261222.1.js",
]
get_website_user_home_page = "tongjianyun.meal_supplier_portal.website_home"
page_renderer = ["tongjianyun.meal_supplier_portal.SupplierPortalRedirect"]
app_include_js = ["/assets/tongjianyun/js/teacher_self.js?v=20261226.teachers.js",
                  "/assets/tongjianyun/js/provision_loader.js?v=20261227.integration.js",
                  "/assets/tongjianyun/js/kitchen_context.js?v=20261225.1.js",
                  "/assets/tongjianyun/js/suite_navigation.js?v=20261228.flow2.js",
                  "/assets/tongjianyun/js/meal_workflow_profiles.js?v=20261207.canteen", "/assets/tongjianyun/js/meal_workflow_ui.js?v=20261128.4", "/assets/tongjianyun/js/meal_overview.js?v=20261209.staffing", "/assets/tongjianyun/js/meal_list_filters.js?v=20261124.7", "/assets/tongjianyun/js/meal_desk.js?v=20261225.handoff.js",
                  "/assets/tongjianyun/js/weekly_meal_service.js?v=20261225.handoff.js"]
app_include_css = ["/assets/tongjianyun/css/school_center.css?v=20261224.org2.css",
                   "/assets/tongjianyun/css/canteen_cockpit.css?v=20261223.flow.css",
                   "/assets/tongjianyun/css/regional_complaints.css?v=20261221.complaints.css",
    "/assets/tongjianyun/css/nutrition_reports.css?v=20261221.nutrition.css",
    "/assets/tongjianyun/css/regional_warnings.css?v=20261221.warnings.css",
    "/assets/tongjianyun/css/regional_inventory.css?v=20261221.inventory.css",
    "/assets/tongjianyun/css/regional_bureau.css?v=20261221.bureau.css",
    "/assets/tongjianyun/css/regional_ledgers.css?v=20261220.ledgers.css",
    "/assets/tongjianyun/css/regional_alarms.css?v=20261220.alarm1.css",
                   "/assets/tongjianyun/css/regional_video.css?v=20261220.video1.css",
                   "/assets/tongjianyun/css/regional_funds.css?v=20261220.settlement.css",
                   "/assets/tongjianyun/css/regional_pricing.css?v=20261219.1.css",
                   "/assets/tongjianyun/css/regional_trade.css?v=20261218.2.css",
                   "/assets/tongjianyun/css/suite_navigation.css?v=20261228.setup1.css",
                   "/assets/tongjianyun/css/meal_desk.css?v=20261202.archive", "/assets/tongjianyun/css/meal_workflow.css?v=20261128.4", "/assets/tongjianyun/css/canteen_policy.css?v=20261207.design3", "/assets/tongjianyun/css/canteen_staffing.css?v=20261209.design", "/assets/tongjianyun/css/canteen_profile.css?v=20261207.design2", "/assets/tongjianyun/css/canteen_credential.css?v=20261228.ocr1", "/assets/tongjianyun/css/credential_scan.css?v=20261228.ocr1", "/assets/tongjianyun/css/meal_term_project.css?v=20261207.3", "/assets/tongjianyun/css/meal_term_calendar.css?v=20261207", "/assets/tongjianyun/css/canteen_delivery.css?v=20261202.arrival", "/assets/tongjianyun/css/canteen_reconciliation.css?v=20261202.payment", "/assets/tongjianyun/css/canteen_receiving.css?v=20261202.bulk-check1", "/assets/tongjianyun/css/kitchen_day.css?v=20261225.handoff"]
app_home = "/desk/膳食与食堂"
app_logo_url = "/assets/tongjianyun/images/tongjianyun-logo-20261029.svg"
add_to_apps_screen = [{"name": app_name, "title": app_title, "route": app_home, "logo": app_logo_url}]
before_install = "tongjianyun.business_roles.ensure_roles"
before_migrate = before_install
_weekly_workflow_seed = "tongjianyun.canteen_ops.weekly_workflow_setup.ensure_weekly_workflow"
_default_calendars = "tongjianyun.setup.education_school_calendar.install_default_calendars"
_default_classes = "tongjianyun.education_meal_classes.install_default_classes"
_submit_fee_templates = "tongjianyun.setup.education_fee_templates.submit_configured"
after_migrate = [
    before_install,
    "tongjianyun.reports_setup.install",
    "tongjianyun.nutrition_setup.install",
    "tongjianyun.standard_recipe_setup.install",
    "tongjianyun.meal_planning_setup.install_meal_planning",
    "tongjianyun.canteen_ops.request_board.install",
    "tongjianyun.ingredient_library_setup.install",
    "tongjianyun.weekly_menu_setup.install",
    "tongjianyun.canteen_ops.setup.install_project_fields",
    "tongjianyun.canteen_ops.setup.install_public_notice_field",
    "tongjianyun.meal_order_quotation.install",
    "tongjianyun.meal_inquiry_layout.install",
    "tongjianyun.canteen_ops.inquiry_board.install",
    "tongjianyun.canteen_ops.receiving_board.install",
    _weekly_workflow_seed,
    "tongjianyun.business_admin.install",
    "tongjianyun.canteen_ops.credential_opening.record_all_openings",
    "tongjianyun.education_meal_classes.install_fields",
    "tongjianyun.education_meal_students.install_fields",
    "tongjianyun.setup.education_sidebar.install",
    "tongjianyun.setup.education_fee_templates.install",
    "tongjianyun.canteen_ops.home_setup.install",
    "tongjianyun.tongjianyun_supervision.setup.install",
    "tongjianyun.tongjianyun_cockpit.setup.install",
    "tongjianyun.tongjianyun_school.setup.install",
    "tongjianyun.tongjianyun_family.setup.install",
    "tongjianyun.tongjianyun_mobile.setup.install",
    "tongjianyun.tongjianyun_supplier.setup.install",
    "tongjianyun.tongjianyun_integrations.setup.install",
    "tongjianyun.tongjianyun_patrol.setup.install",
    "tongjianyun.tongjianyun_visual.setup.install",
    "tongjianyun.tongjianyun_intelligence.setup.install",
    "tongjianyun.canteen_ops.warehouse_setup.install",
]
_clean_item_groups = "tongjianyun.item_group_cleanup.remove_unused_presets"
after_install = [
    "tongjianyun.canteen_ops.weekly_workflow_setup.install_weekly_workflow" if step == _weekly_workflow_seed else step
    for step in after_migrate
] + [_submit_fee_templates, _default_calendars, _default_classes, _clean_item_groups]
after_migrate.extend([_default_calendars, _default_classes, "tongjianyun.canteen_ops.flow_assistant.sync_installed"])
setup_wizard_success = [
    "tongjianyun.ingredient_library_setup.ensure_food_masters",
    "tongjianyun.canteen_ops.warehouse_setup.install",
    "tongjianyun.setup.education_fee_templates.install",
    _submit_fee_templates,
    _default_calendars,
    _default_classes,
    _clean_item_groups,
]
scheduler_events = {"daily": ["tongjianyun.canteen_ops.reminders.send_expiry_reminders",
                              "tongjianyun.canteen_ops.credential_opening.record_all_openings"]}
doctype_js = {
    "Course": ["public/js/education_fees.js", "public/js/education_grading.js"],
    "Admission Register": "public/js/education_course_admission.js",
    "Student Batch Name": "public/js/education_meal_classes.js",
    "Student": "public/js/education_meal_students.js",
    "Fee Term": "public/js/education_fees.js",
    "BOM": "public/js/standard_recipes.js",
    "Purchase Invoice": "public/js/meal_settlement.js",
    "Payment Entry": "public/js/canteen_payment_entry.js",
    "Stock Entry": "public/js/kitchen_stock_entry.js",
    "Item": ["public/js/standard_dishes.js", "public/js/standard_ingredients.js"],
    "Meal Planning Week": ["public/js/meal_portions.js", "public/js/weekly_menu_workspace.js",
                           "public/js/weekly_menu_editor.js",
                           "public/js/canteen_forms.js"],
    "Meal Plan Adjustment": ["public/js/meal_portions.js", "public/js/meal_adjustment_portions.js",
                             "public/js/canteen_forms.js"],
    **{doctype: "public/js/canteen_forms.js" for doctype in (*_CANTEEN_DOCTYPES, "Meal Kitchen Day",
                                                           "Request for Quotation")},
    "Tongjianyun Canteen Credential": ["public/js/credential_scan.js", "public/js/canteen_credential.js"],
    "Tongjianyun Canteen Delivery": ["public/js/canteen_forms.js", "public/js/delivery_lots.js",
                                     "public/js/delivery_lots_bulk.js"],
    "Tongjianyun Canteen Purchase Dispatch": ["public/js/canteen_forms.js", "public/js/canteen_dispatch.js"],
    "Request for Quotation": ["public/js/canteen_forms.js", "public/js/meal_inquiry.js"],
    "Tongjianyun Meal Weekly Task": ["public/js/canteen_forms.js", "public/js/weekly_task_menu.js"],
    "Tongjianyun Meal Term Project": ["public/js/canteen_forms.js", "public/js/meal_term_calendar.js",
                                      "public/js/meal_term_project.js"],
}
doctype_list_js = {"Student": "public/js/meal_rollcall.js", "Student Attendance": "public/js/meal_rollcall.js",
                   "Department": "public/js/department_list.js",
                   "Meal Kitchen Day": "public/js/kitchen_day_board.js",
                   "Tongjianyun Canteen Delivery": "public/js/delivery_board.js",
                   "Purchase Order": "public/js/meal_purchase_order_list.js",
                   "Request for Quotation": "public/js/meal_inquiry_board.js",
                    "BOM": "public/js/standard_recipe_list.js",
                    "Item": ["public/js/standard_dish_list.js", "public/js/standard_ingredient_list.js"],
                   "Tongjianyun Canteen Receiving": "public/js/canteen_receiving_list.js",
                   "Tongjianyun Food Sample": "public/js/canteen_sample_list.js"}
extend_doctype_class = {
    "Academic Term": ["tongjianyun.setup.education_school_calendar.SchoolAcademicTerm"],
    "Fee Category": ["tongjianyun.education_fees.SchoolFeeCategory"],
    "Admission Register": ["tongjianyun.education_course_billing.TuitionExemptAdmission"],
    "Student Batch Name": ["tongjianyun.education_meal_classes.MealRosterClass"],
    "Student": ["tongjianyun.education_meal_students.MealRosterStudent"],
    "Student Leave Application": ["tongjianyun.education_meal_students.MealRosterLeave"],
    "Student Attendance": ["tongjianyun.education_meal_students.MealRosterAttendance"],
    "Meal Planning Week": ["tongjianyun.canteen_ops.service_calendar.CalendarWeek"],
    "Production Plan": ["tongjianyun.weekly_menu_editor.MealMenuDraftPlan"],
    "BOM": ["tongjianyun.meal_portions.MealExecutionBOM"],
}
doc_events = {
    "Course": {"validate": [
        "tongjianyun.education_fees.validate_course_fee_term",
        "tongjianyun.education_course_billing.validate_course_exemption",
    ]},
    "Student Applicant": {
        "before_validate": "tongjianyun.education_course_billing.set_admission_fee_term",
        "validate": "tongjianyun.education_meal_classes.validate_applicant_batch",
    },
    "Course Enrollment": {"before_validate": "tongjianyun.education_course_billing.set_admission_fee_term"},
    "Fee Term": {
        "before_submit": "tongjianyun.setup.education_fee_templates.validate_template_policy",
        "onload": "tongjianyun.setup.education_fee_templates.show_configuration_issues",
        "validate": [
            "tongjianyun.education_fees.validate_fee_term",
            "tongjianyun.education_course_billing.validate_exempt_fee_term",
        ],
    },
    "Request for Quotation": {"validate": "tongjianyun.canteen_ops.inquiry_board.validate_rfq"},
    "Supplier Quotation": {"validate": "tongjianyun.tongjianyun_supervision.admission_rules.quotation",
                           "before_save": "tongjianyun.canteen_ops.quotation_review.protect_returned",
                           "before_insert": "tongjianyun.canteen_ops.inquiry_board.guard_new_quote", "before_submit": "tongjianyun.canteen_ops.purchasing.validate_meal_quote_submission"},
    "Company": {"on_update": [
        "tongjianyun.dish_guide_catalog.on_company_created",
        "tongjianyun.canteen_ops.warehouse_setup.on_company_created",
        "tongjianyun.setup.education_fee_templates.on_company_created",
        "tongjianyun.setup.education_school_calendar.on_company_created",
        "tongjianyun.education_meal_classes.on_company_created",
    ]},
    "Item": {
        "before_insert": [
            "tongjianyun.education_fees.mark_fee_item",
            "tongjianyun.dish_library.validate_new_dish",
            "tongjianyun.ingredient_library.set_ingredient_code",
        ],
        "validate": "tongjianyun.ingredient_library.validate_ingredient",
    },
    "Tongjianyun Meal Publication": {
        "on_submit": ["tongjianyun.canteen_ops.publication_data.published", "tongjianyun.canteen_ops.outside_meals.queue"],
        "on_cancel": "tongjianyun.canteen_ops.outside_meals.queue",
    },
    "Tongjianyun Meal Delivery Handover": {event: "tongjianyun.canteen_ops.outside_meals.queue" for event in ("on_submit","on_cancel")},
    "Meal Planning Week": {
        "before_validate": "tongjianyun.canteen_ops.service_calendar.apply_calendar",
        "validate": ["tongjianyun.weekly_menu_editor.validate_menu_for_submission",
                     "tongjianyun.canteen_ops.task_menus.validate_week_owner"],
        "before_submit": ["tongjianyun.tongjianyun_supervision.food_scope.week", "tongjianyun.recipe_nutrition.freeze_week"],
        "on_submit": ["tongjianyun.canteen_ops.publication_data.prepare",
                      "tongjianyun.tongjianyun_supervision.meal_cost.freeze"],
        "on_update": "tongjianyun.canteen_ops.menu_workflow.after_save",
        "on_trash": ["tongjianyun.weekly_menu_editor.delete_draft_meal_plans", "tongjianyun.canteen_ops.task_menus.sync_menu"],
        "on_cancel": "tongjianyun.canteen_ops.task_menus.sync_menu",
        "on_change": "tongjianyun.canteen_ops.task_menus.sync_menu",
    },
    "Meal Kitchen Day": {
        event: "tongjianyun.canteen_ops.term_projects.queue_day" for event in ("on_submit", "on_cancel")
    },
    "Tongjianyun Meal Term Project": {
        "before_submit": ["tongjianyun.canteen_ops.term_schedule.freeze_calendar",
                          "tongjianyun.canteen_ops.term_projects.attach_management_project"],
        "on_submit": "tongjianyun.canteen_ops.term_projects.generate_on_submit",
        "on_update": "tongjianyun.canteen_ops.term_projects.queue_term",
        "on_update_after_submit": "tongjianyun.canteen_ops.term_projects.queue_term",
    },
    "Tongjianyun Meal Weekly Task": {
        **{event: "tongjianyun.canteen_ops.term_projects.queue_weekly_task" for event in ("on_update", "on_cancel")},
        "on_trash": "tongjianyun.canteen_ops.term_projects.close_management_task",
    },
    "Task": {"validate": "tongjianyun.canteen_ops.term_projects.protect_task"},
    "Production Plan": {"before_validate": "tongjianyun.meal_portions.validate_plan_scope",
                        "validate": "tongjianyun.tongjianyun_supervision.food_scope.plan"},
    "Meal Plan Adjustment": {
        "on_submit": ["tongjianyun.canteen_ops.family_menu.refresh_publication",
                      "tongjianyun.tongjianyun_supervision.meal_cost.freeze"],
        "on_cancel": "tongjianyun.canteen_ops.family_menu.refresh_publication",
        "validate": "tongjianyun.meal_portions.validate_adjustment",
        "before_submit": ["tongjianyun.meal_portions.submit_adjustment", "tongjianyun.tongjianyun_supervision.food_scope.adjustment",
                          "tongjianyun.recipe_nutrition.freeze_adjustment"],
    },
    "Material Request": {
        "before_submit": "tongjianyun.tongjianyun_mobile.stock.guard",
        "before_validate": "tongjianyun.meal_purchasing.check_meal_request_submit_access",
        "validate": "tongjianyun.tongjianyun_supervision.food_scope.procurement",
        "on_cancel": "tongjianyun.canteen_ops.term_projects.queue_request",
    },
    "Purchase Order": {
        "validate": ["tongjianyun.tongjianyun_supervision.admission_rules.purchase",
                     "tongjianyun.tongjianyun_supervision.food_scope.procurement"],
        "before_submit": "tongjianyun.canteen_ops.purchasing.check_order",
        "before_update_after_submit": "tongjianyun.canteen_ops.purchasing.check_order",
    },
    "Purchase Receipt": {
        "before_submit": ["tongjianyun.tongjianyun_mobile.stock.guard", "tongjianyun.canteen_ops.purchasing.check_receipt",
                          "tongjianyun.canteen_ops.inventory.on_purchase_return"],
        "before_cancel": "tongjianyun.canteen_ops.inventory.check_cancel",
    },
    "Stock Entry": {"onload": "tongjianyun.meal_kitchen.stock_order_onload",
                    "before_submit": ["tongjianyun.tongjianyun_mobile.stock.guard", "tongjianyun.canteen_ops.inventory.check_stock_entry"],
                    "before_cancel": "tongjianyun.canteen_ops.inventory.check_cancel"},
    "Payment Entry": {"onload": "tongjianyun.canteen_ops.supplier_payments.add_report_link",
                      "before_submit": ["tongjianyun.role_controls.independent_payment",
                                        "tongjianyun.canteen_ops.meal_settlement.check_payment"]},
    "Purchase Invoice": {"before_submit": ["tongjianyun.canteen_ops.finance.check_invoice",
                                         "tongjianyun.canteen_ops.weekly_settlement.confirm_portions"]},
    "Journal Entry": {"before_submit": "tongjianyun.canteen_ops.finance.check_journal"},
    "BOM": {
        "before_insert": "tongjianyun.standard_recipes.default_new_recipe_age",
        "validate": ["tongjianyun.meal_portions.protect_recipe", "tongjianyun.standard_recipes.validate_recipe"],
        "before_update_after_submit": "tongjianyun.meal_portions.protect_recipe",
        "before_cancel": "tongjianyun.meal_portions.protect_recipe",
        "on_trash": "tongjianyun.meal_portions.protect_recipe",
        "before_save": "tongjianyun.standard_recipes.save_draft",
        "before_submit": ["tongjianyun.standard_recipes.publish_recipe", "tongjianyun.recipe_nutrition.freeze_recipe"],
        "on_update": "tongjianyun.dish_library.enroll_from_recipe",
        "on_submit": "tongjianyun.ingredient_library.enroll_from_recipe",
    },
}

# Existing tables remain readable by administrators; no historical record can be mutated.
permission_query_conditions = {name: "tongjianyun.archive.query_condition" for name in _LEGACY_DOCTYPES} | _CANTEEN_QUERIES
has_permission = {name: "tongjianyun.archive.document_permission" for name in _LEGACY_DOCTYPES} | {
    name: "tongjianyun.canteen_ops.common.scoped_permission" for name in _CANTEEN_DOCTYPES
}


for _record in _MEAL_RECORDS:
    permission_query_conditions[_record] = "tongjianyun.canteen_ops.meal_permissions." + _record.lower().replace(" ", "_")
    has_permission[_record] = "tongjianyun.canteen_ops.meal_operations.permitted"
    doctype_js[_record] = "public/js/meal_operations.js"
doctype_js["Material Request"] = "public/js/canteen_forms.js"


# Install after native list scripts, keeping actions such as receiving scans and label printing.

for _dt in {target for _, _, entries in _MEAL_GROUPS for kind, target, _, _ in entries if kind == "DocType"}:
    _previous = doctype_list_js.get(_dt)
    doctype_list_js[_dt] = ([_previous] if isinstance(_previous, str) else (_previous or [])) + [
        "public/js/meal_desk_list.js"
    ]

# Preserve the original ordering when both applications handled the same event.


def _handlers(value):
    return list(value) if isinstance(value, (tuple, list)) else [value]


def _combine_hooks(first, second):
    result = dict(first)
    for key, value in second.items():
        result[key] = _handlers(result[key]) + _handlers(value) if key in result else value
    return result


doctype_js = _combine_hooks(_core.doctype_js, doctype_js)
doctype_list_js = _combine_hooks(_core.doctype_list_js, doctype_list_js)
extend_doctype_class = _combine_hooks(_core.extend_doctype_class, extend_doctype_class)
permission_query_conditions = _combine_hooks(_core.permission_query_conditions, permission_query_conditions)
has_permission = _combine_hooks(_core.has_permission, has_permission)
doc_events = {
    name: _combine_hooks(_core.doc_events.get(name, {}), doc_events.get(name, {}))
    for name in dict.fromkeys([*_core.doc_events, *doc_events])
}
scheduler_events = _combine_hooks(_core.scheduler_events, scheduler_events)
scheduler_events["cron"] = {
    **scheduler_events.get("cron", {}),
    "*/10 * * * *": [*scheduler_events.get("cron", {}).get("*/10 * * * *", []),
                     "tongjianyun.tongjianyun_visual.jobs.tick",
                     "tongjianyun.tongjianyun_intelligence.jobs.tick",
                     "tongjianyun.tongjianyun_integrations.directory.dispatch_due",
                     "tongjianyun.tongjianyun_mobile.notifications.dispatch"],
    "* * * * *": [*scheduler_events.get("cron", {}).get("* * * * *", []),
                  "tongjianyun.tongjianyun_cockpit.incidents.check_connections",
                  "tongjianyun.tongjianyun_patrol.jobs.tick"],
}
override_whitelisted_methods = dict(_core.override_whitelisted_methods)
boot_session = _core.boot_session
after_request = [*_core.after_request, "tongjianyun.web_injection.supplier_login_home",
                 "tongjianyun.tongjianyun_supervision.regional_home.login_home"]
after_app_install = _core.after_app_install
after_install = [_core.after_install, *after_install]
after_migrate = [_core.after_migrate, *after_migrate]

doc_events["Tongjianyun Weekly Meal Service"] = {"validate": "tongjianyun.canteen_ops.service_flow.validate_service",
    "before_cancel": "tongjianyun.canteen_ops.service_flow.validate_archive_cancel"}

# The native designer owns the workflow graph. The weekly form links to operational evidence.
# Only meal-linked native documents are subject to the enabled weekly workflow.
_weekly_sources = ("Meal Planning Week", "Tongjianyun Meal Publication", "Material Request", "Purchase Order",
                "Tongjianyun Canteen Delivery", "Tongjianyun Canteen Receiving", "Stock Entry", "Meal Kitchen Day",
                "Tongjianyun Meal Delivery Handover", "Tongjianyun Food Sample", "Tongjianyun Meal Companion",
                "Tongjianyun Meal Class Feedback", "Tongjianyun Meal Diet Handover", "Tongjianyun Meal Safety Check",
                "Tongjianyun Meal Weekly Task", "Tongjianyun Canteen Reconciliation")
for _source in _weekly_sources:
    _events = doc_events.setdefault(_source, {})
    _existing = _events.get("before_submit", [])
    _events["before_submit"] = ["tongjianyun.canteen_ops.service_flow.guard_source_submit",
                                *([_existing] if isinstance(_existing, str) else _existing)]

for _source in (*_weekly_sources, "Tongjianyun Meal Family Opinion",
                "Tongjianyun Canteen Finding", "Tongjianyun Canteen Finance Request", "Purchase Receipt",
                "Purchase Invoice", "Payment Entry", "Journal Entry", "Tongjianyun Meal Diet Arrangement",
                "Tongjianyun Canteen Credential", "Tongjianyun Canteen Policy", "Tongjianyun Canteen Training",
                "Tongjianyun Canteen Staffing Rule"):
    for _event in ("on_update", "on_update_after_submit", "on_cancel"):
        _events = doc_events.setdefault(_source, {})
        _existing = _events.get(_event, [])
        _events[_event] = [*([_existing] if isinstance(_existing, str) else _existing),
                           "tongjianyun.canteen_ops.service_flow.flag_archived_evidence"]

for _source in ("Purchase Receipt", "Stock Entry", "Meal Kitchen Day", "Stock Reconciliation"):
    for _event in ("on_submit", "on_cancel"):
        _events = doc_events.setdefault(_source, {})
        _existing = _events.get(_event, [])
        _events[_event] = [*([_existing] if isinstance(_existing, str) else _existing),
                           "tongjianyun.canteen_ops.service_flow.queue_stock_refresh"]

doc_events["Purchase Order"] = _combine_hooks(doc_events.get("Purchase Order", {}), {
    "before_validate": "tongjianyun.canteen_ops.service_flow.bind_order_week"})
permission_query_conditions["Tongjianyun Weekly Meal Service"] = "tongjianyun.canteen_ops.service_flow.weekly_permission_query"
doc_events["File"] = _combine_hooks(doc_events.get("File", {}), {
    "on_update": "tongjianyun.canteen_ops.week_execution_scope.flag_changed_file",
    "after_delete": "tongjianyun.canteen_ops.week_execution_scope.flag_changed_file",
})
has_permission["Tongjianyun Weekly Meal Service"] = "tongjianyun.canteen_ops.meal_operations.permitted"

doctype_js["Workflow"] = _combine_hooks(doctype_js, {"Workflow": "public/js/meal_workflow_form.js"})["Workflow"]


permission_query_conditions = _combine_hooks(permission_query_conditions, _SCHOOL_QUERIES)
permission_query_conditions = _combine_hooks(permission_query_conditions, _NATIVE_QUERIES)
has_permission = _combine_hooks(has_permission, _SCHOOL_HAS_PERMISSION)
has_permission = _combine_hooks(has_permission, _NATIVE_HAS_PERMISSION)
doc_events["User"] = _combine_hooks(doc_events.get("User", {}), {
    "before_validate": "tongjianyun.school_accounts.limit_new_account_roles",
    "validate": ["tongjianyun.role_controls.validate_user", "tongjianyun.account_login.check_user"],
    "on_update": "tongjianyun.canteen_ops.flow_assistant.sync_user",
})
doc_events["Supplier"] = _combine_hooks(doc_events.get("Supplier", {}), {
    "before_validate": "tongjianyun.business_admin_scope.restrict_new_supplier",
})


# Remember the first successful opening check when its source records change.
for _source, _hooks in {
    "Tongjianyun Canteen Credential": {"on_submit": "credential_submitted"},
    "Tongjianyun Canteen": {"on_update": "canteen_updated"},
    "Tongjianyun Canteen Staffing Rule": {"on_submit": "roster_changed"},
    "Shift Assignment": {"on_submit": "roster_changed", "on_update_after_submit": "roster_changed"},
}.items():
    doc_events[_source] = _combine_hooks(doc_events.get(_source, {}), {
        event: f"tongjianyun.canteen_ops.credential_opening.{handler}" for event, handler in _hooks.items()
    })

# Additional per-account limits only subtract from native role grants.
has_permission = _combine_hooks(has_permission, dict.fromkeys(
    _POLICY_DOCUMENTS, "tongjianyun.account_policy.document_access"))
for _source in _POLICY_DOCUMENTS:
    doc_events[_source] = _combine_hooks(doc_events.get(_source, {}), {
        _event: "tongjianyun.account_policy.enforce"
        for _event in ("before_validate", "before_update_after_submit")
    })

doc_events["Email Queue"] = _combine_hooks(doc_events.get("Email Queue", {}), {
    "before_insert": "tongjianyun.account_login.block_internal_mail",
})

# Effective multi-school access follows the application role, including revocation.
for _source, _events in {
    "User": ("on_update",), "Role": ("on_update",),
    "User Permission": ("on_update", "after_delete"),
    "Company": ("after_insert",), "Tongjianyun Canteen": ("after_insert",),
    "Student Batch Name": ("after_insert",), "Warehouse": ("after_insert",),
}.items():
    doc_events[_source] = _combine_hooks(doc_events.get(_source, {}), {
        _event: "tongjianyun.app_admin_scope.on_change" for _event in _events
    })

# School-level restrictions complement the native grant and all existing document checks.
_menu_guard = "tongjianyun.tongjianyun_supervision.menu_access."
extend_bootinfo = [_menu_guard + "boot", "tongjianyun.tongjianyun_integrations.teacher_self.boot"]
auth_hooks = [_menu_guard + "guard_rpc", "tongjianyun.tongjianyun_supervision.staff.guard_request"]
on_login = ["tongjianyun.tongjianyun_supervision.staff.guard_login"]
extend_doctype_class = _combine_hooks(extend_doctype_class, {
    "Page": [_menu_guard + "SchoolPage"], "Report": [_menu_guard + "SchoolReport"],
})
permission_query_conditions = _combine_hooks(permission_query_conditions, dict.fromkeys(
    _MENU_DOCTYPES, _menu_guard + "query"))
has_permission = _combine_hooks(has_permission, dict.fromkeys(_MENU_DOCTYPES, _menu_guard + "document"))

# Extend Frappe Flow in the app, retaining native permissions and session history.
_flow = "tongjianyun.native_flow."
extend_bootinfo.append("tongjianyun.flow_setup.boot")
flow_agents = [_flow + "agents"]
after_install.append(_flow + "sync_installed")
after_migrate.append(_flow + "sync_installed")
_flow_records = ("Flow Agent", "Flow Model", "Flow Session", "Flow Run")
permission_query_conditions = _combine_hooks(permission_query_conditions, dict.fromkeys(_flow_records, _flow + "condition"))
has_permission = _combine_hooks(has_permission, dict.fromkeys(_flow_records, _flow + "permitted"))
doc_events["User"] = _combine_hooks(doc_events["User"], {
    "before_validate": _flow + "before_user",
    "on_update": _flow + "sync_user",
})
for _record, _guard in (("Flow Session", "protect_session"), ("DocShare", "prevent_sharing"),
                        ("Flow Trigger", "prevent_triggers")):
    doc_events[_record] = _combine_hooks(doc_events.get(_record, {}), {"validate": _flow + _guard})
for _api in ("frappe.flow.api.", "frappe.flow.api.api."):
    override_whitelisted_methods[_api + "find_users"] = _flow + "find_users"
    override_whitelisted_methods[_api + "boot"] = _flow + "boot"
for _source in _MENU_DOCTYPES:
    doc_events[_source] = _combine_hooks(doc_events.get(_source, {}), {
        _event: _menu_guard + "enforce"
        for _event in ("before_insert", "before_validate", "before_update_after_submit", "before_cancel", "on_trash")
    })

# Invalidate the screen only after a successful transaction. No record data in the event.
for _source in ("Meal Planning Week", "Meal Kitchen Day", "Tongjianyun Food Sample",
                "Tongjianyun Meal Safety Check", "Tongjianyun Meal Companion", "Tongjianyun Safety Ledger",
                "Purchase Receipt", "Purchase Order", "Payment Entry", "Journal Entry",
                "Student", "Student Batch Name", "Student Leave Application", "Tongjianyun Canteen Credential",
                "Supplier", "Tongjianyun Complaint", "Tongjianyun Video Point", "Tongjianyun School Access"):
    doc_events[_source] = _combine_hooks(doc_events.get(_source, {}), {
        _event: "tongjianyun.tongjianyun_cockpit.api.changed"
        for _event in ("on_update", "on_update_after_submit", "on_cancel", "after_delete")
    })
