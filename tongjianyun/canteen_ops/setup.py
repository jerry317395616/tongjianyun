from pathlib import Path

import frappe

def install_project_fields():
    from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

    from tongjianyun.canteen_ops.term_projects import PROJECT_RESPONSIBLE

    create_custom_fields({"Project": [{
        "fieldname": PROJECT_RESPONSIBLE, "fieldtype": "Link", "options": "User",
        "label": "膳食项目负责人", "insert_after": "company", "module": "Tongjianyun",
        "read_only": 1, "no_copy": 1, "depends_on": f"eval:doc.{PROJECT_RESPONSIBLE}",
    }]})


def install_public_notice_field():
    from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
    if frappe.db.exists("DocType", "Meal Plan Adjustment"):
        create_custom_fields({"Meal Plan Adjustment": [{
            "fieldname": "custom_tjy_family_notice", "fieldtype": "Small Text", "module": "Tongjianyun",
            "label": "公示变更原因", "insert_after": "reason",
            "description": "随食谱公示向家长展示，请仅填写适于公开的换菜或停餐原因。",
        }]})


def report_names():
    folder = Path(__file__).parents[1] / "tongjianyun" / "report"
    return tuple(
        " ".join(part.capitalize() for part in path.name.split("_"))
        for path in sorted(folder.glob("tongjianyun_canteen_*"))
        if path.name != "tongjianyun_canteen_staffing_analysis" and (path / f"{path.name}.json").is_file()
    )
