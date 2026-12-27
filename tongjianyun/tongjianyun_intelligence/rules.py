"""Deterministic checks. No network, model calls or document writes."""

from decimal import Decimal, ROUND_HALF_UP

DEFAULT = dict(
    enabled=False,
    hour=8,
    limit=1,
    disabled=[],
    triggers=["vision", "patrol", "safety", "stock", "menu", "funds"],
)

# key, job code, capability, subject, label, destination
PROFILES = (
    ("director", "DIRECTOR", "园务简报", "overview", "待办与本周环节", ""),
    ("menu", "HEALTH", "营养食谱", "menu", "周营养覆盖、重复菜品与偏离项", "menu"),
    ("stock", "STOCK", "库存预测", "forecast", "七日缺口与配送依赖", "stock"),
    ("buyer", "BUYER", "采购跟进", "buy", "申请、询价与订单", "stock"),
    ("delivery", "RECEIVER", "到货核对", "delivery", "验收进度与异常", "trace"),
    ("safety", "SAFETY", "食安检查", "safety", "留样、整改和逾期事项", "risk"),
    ("kitchen", "KITCHEN", "供餐日结", "kitchen", "逐餐记录与日结", "check"),
    ("vision", "TEACHER", "就餐核验", "vision", "班级反馈与视觉计数", "check"),
    ("patrol", "SAFETY", "巡检跟进", "patrol", "正式任务与报警复核", "risk"),
    ("funds", "FINANCE", "经费核对", "accounts", "入库、对账与票款", "funds"),
    ("cost", "DIRECTOR", "成本分析", "cost", "月度耗用与每餐成本", "cost"),
)
BY_ID = {row[0]: row for row in PROFILES}
SIGNALS = {
    "vision": ("待核验",),
    "patrol": ("待确认报警", "逾期报警", "任务失败"),
    "safety": ("当前到期待处置", "当前待整改", "当前待复核", "当前逾期未闭环"),
    "stock": ("预测缺口品种", "待确认配送行", "采购单位待核对行"),
    "menu": ("偏离参考指标", "待补或待编排指标", "待编排餐次"),
    "funds": (
        "暂缓对账明细",
        "当前未对账入库明细",
        "供应商已确认待园方复核明细",
        "票款差额待复查",
    ),
    "cost": ("所选月待核对天数",),
    "buyer": ("草稿订单价格待复核行", "需核对报价渠道的询价单"),
}


def findings(data, policy):
    items = []
    for code, keys in SIGNALS.items():
        if code in policy["disabled"] or code not in policy["triggers"]:
            continue
        facts = data.get(code, {})
        for k in keys:
            count = facts.get(k)
            if type(count) in (int, float) and count >= policy["limit"]:
                items.append(dict(code=code, label=k, count=count, tab=BY_ID[code][-1]))
    return items


def forecast(persons, meals, price, change, waste):
    if (
        type(persons) is not int
        or not 1 <= persons <= 100000
        or type(meals) is not int
        or not 1 <= meals <= 93
    ):
        raise ValueError
    if not all(type(v) in (int, float) for v in (price, change, waste)):
        raise ValueError
    if not (0 < price <= 10000 and -100 <= change <= 500 and 0 <= waste <= 50):
        raise ValueError

    def money(value):
        return float(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))

    base = Decimal(str(price)) * persons * meals
    adjusted = base * (100 + Decimal(str(change))) / (100 - Decimal(str(waste)))
    return {
        "就餐人次": persons * meals,
        "基准食材费": money(base),
        "推演食材费": money(adjusted),
        "预算变化": money(adjusted - base),
        "推演每餐成本": money(adjusted / (persons * meals)),
    }


def compare(rows, kitchen, groups):
    # A partial class capture must never be presented as a whole-canteen count.
    output = []
    for slot in sorted({x["meal"] for x in rows} | set(kitchen)):
        part = [x for x in rows if x["meal"] == slot]
        complete = (
            groups
            and len(groups) == len(part)
            and {x["batch"] for x in part} == set(groups)
        )

        def total(field):
            values = [x.get(field) for x in part]
            return (
                sum(values)
                if complete and all(type(x) is int for x in values)
                else None
            )

        actual = kitchen.get(slot, {}).get("actual")
        reported = total("reported")
        output.append(
            dict(
                meal=slot,
                coverage=f"{len(part)}/{len(groups)}",
                reported=reported,
                detected=total("detected"),
                plan=kitchen.get(slot, {}).get("plan"),
                actual=actual,
                gap=actual - reported
                if reported is not None and actual is not None
                else None,
            )
        )
    return output
