"""Stable menu identities from the same definitions as the Desk navigation."""

from tongjianyun.canteen_ops.navigation import GROUPS as MEALS
from tongjianyun.setup.education_sidebar import GROUPS as EDUCATION

# Only the native links projected into the Tongjianyun work areas.
NATIVE = (
    (
        "人员与考勤",
        {
            "Employee": "员工档案",
            "Department": "部门",
            "Designation": "职务",
            "Shift Type": "班次类型",
            "Shift Assignment": "排班安排",
            "Employee Checkin": "员工打卡",
            "Attendance": "员工考勤",
            "Leave Application": "员工请假",
            "Salary Slip": "工资单",
            "Payroll Entry": "薪资处理",
        },
    ),
    (
        "采购与资金",
        {
            "Supplier": "供应商档案",
            "Purchase Receipt": "采购收货记录",
            "Purchase Invoice": "采购发票",
            "Payment Entry": "付款记录",
            "Journal Entry": "会计凭证",
        },
    ),
    (
        "资产管理",
        {
            "Asset": "资产档案",
            "Asset Movement": "资产调拨",
            "Asset Repair": "资产维修",
            "Asset Category": "资产分类",
        },
    ),
)
INGREDIENT = "Library:Ingredient"
DISH = "DocType:Item"


def _entries():
    yield "学校管理", "Page", "supplier-desk", "供应商协同办理"
    yield "学校管理", "Page", "mobile-work", "移动工作台"
    yield "学校管理", "Page", "family-publishing", "家校公示管理"
    yield "学校管理", "Page", "school-center", "学校管理中心"
    yield "学校管理", "Page", "integration-center", "第三方集成中心"
    yield "台账分析", "Page", "school-nutrition-reports", "本校营养餐报表"
    yield "检查整改", "Page", "ai-patrol", "AI 智能巡检中心"
    yield "学校管理", "Page", "ai-center", "AI 智能管理中心"
    yield "学校管理", "Page", "ai-visual", "AI 视觉核验中心"
    yield "检查整改", "Page", "canteen-cockpit", "智慧食堂驾驶舱"
    yield "检查整改", "Page", "school-complaints", "本校投诉办理"
    yield "检查整改", "Page", "school-warnings", "本校预警设置"
    yield "检查整改", "Page", "school-ledgers", "专项台账填报"
    yield "食谱编排", "Page", "school-foods", "本校食材库"
    yield "采购验收", "Page", "school-admissions", "本校供应商准入"
    yield "采购验收", "Page", "school-supply-rates", "本校供货价"
    yield "食谱编排", "Page", "school-meal-reference", "本校膳食参考"
    for section, _, items in MEALS:
        for kind, target, label, _ in items:
            if kind == "URL":
                if label == "标准食材库":
                    yield section, "Library", "Ingredient", label
                continue
            yield section, kind, target, label
    for section, _, kind, items in EDUCATION:
        for target, label in items:
            yield "教育 · " + section, kind, target, label
    for section, items in NATIVE:
        for target, label in items.items():
            yield section, "DocType", target, label


ENTRIES = {kind + ":" + target: (section, kind, target, label) for section, kind, target, label in _entries()}
DOCTYPES = tuple(target for _, kind, target, _ in ENTRIES.values() if kind == "DocType")
