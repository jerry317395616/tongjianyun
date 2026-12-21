"""An unlisted statement. Only the public allowlist is exposed."""

import frappe

from tongjianyun.tongjianyun_supervision.regional_nutrition_reports import publication

no_cache = 1
sitemap = 0


def get_context(context):
    context.no_cache = 1
    context.title = "营养餐月结算公示表"
    context.report = publication(frappe.form_dict.get("key"))
    if not context.report:
        context.http_status_code = 404
