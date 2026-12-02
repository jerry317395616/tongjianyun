"""Install the meal desk layouts for native ERPNext requests for quotation."""
import json

RFQ_LAYOUT = "膳食食材询价"
ITEM_LAYOUT = "膳食食材询价明细"
SUPPLIER_LAYOUT = "膳食食材询价供应商"


def install():
    from tongjianyun.canteen_ops.navigation import install_navigation
    from tongjianyun.standard_recipe_setup import DISH_OPTIONS, MODULE, _save_layout

    _save_layout("Request for Quotation Item", ITEM_LAYOUT, {
        "item_name": {"label": "食材名称", "in_list_view": 1},
        "item_code": {"label": "物料编码", "in_list_view": 0},
        "qty": {"label": "询价数量", "in_list_view": 1},
        "uom": {"label": "单位", "in_list_view": 1},
        "schedule_date": {"label": "需求日期", "in_list_view": 1},
    }, is_child_table=1)
    _save_layout("Request for Quotation Supplier", SUPPLIER_LAYOUT, {
        "supplier": {"label": "供应商", "in_list_view": 1},
        "contact": {"label": "联系人", "in_list_view": 1},
        "email_id": {"label": "电子邮箱", "in_list_view": 1},
        "send_email": {"label": "发送邮件", "in_list_view": 1},
    }, is_child_table=1)
    _save_layout("Request for Quotation", RFQ_LAYOUT, {
        "company": {"label": "园所"},
        "transaction_date": {"label": "询价日期"},
        "suppliers": {"label": "询价供应商"},
        "items": {"label": "询价食材"},
    }, child_tables=[
        {"table_fieldname": "suppliers", "child_layout": SUPPLIER_LAYOUT},
        {"table_fieldname": "items", "child_layout": ITEM_LAYOUT},
    ])
    install_navigation(MODULE, json.dumps(DISH_OPTIONS, ensure_ascii=False))
