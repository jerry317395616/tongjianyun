"""Fixed safe field set shared across views. Do not serialize private payloads."""

import csv
import io

LABELS = dict(
    id="来源编号",
    day="日期",
    time="时间",
    kind="类别",
    title="名称",
    unit="单位/位置",
    slot="餐次",
    person="人员",
    weight="留样量g",
    destroyed="销毁时间",
    destroyer="销毁人",
    state="状态",
    note="详情",
    source="业务来源",
    job="职务",
    mode="管理模式",
    level="包保等级",
    supplier="供应商",
    qty="数量",
    price="每份成本",
    amount="金额",
    people="人数或份数",
    ingredients="原料生重",
    method="烹饪方式",
    reference="关联单据",
    device="设备编号",
    event="运行事件",
    at="最近采集",
    value="读数",
    threshold="阈值",
    temperature="温度℃",
    kg="净重kg",
    confidence="置信度",
    zone="功能区",
    supplied="供餐kg",
    waste="剩余kg",
    ratio="剩余率%",
    attributes="专项字段",
    actions="处理记录",
    energy="能量kcal",
    protein="蛋白质g",
    fat="脂肪g",
    carbohydrate="碳水g",
    calcium="钙mg",
    iron="铁mg",
    vitamin_c="维C mg",
)


def flat(row):
    r = dict(row)
    if r.get("kind") in ("反食品浪费", "反食品浪费登记"):
        r["supplied"] = r.pop("amount", None)
    if r.get("grams"):
        r["weight"] = r["grams"]
    r["attributes"] = " · ".join(
        str(k) + " " + str(v) for k, v in r.get("attributes", {}).items()
    )
    r["actions"] = " | ".join(
        " ".join(str(a.get(k, "")) for k in ["at", "by", "action", "note"])
        for a in r.get("actions", [])
    )
    for k, m in r.get("metrics", {}).items():
        if m["value"] is not None:
            r[k] = str(m["value"]) + ("（估）" if m.get("estimated") else "")
    return r


def safe(v):
    v = str(v if v is not None else "")
    return "'" + v if v.lstrip().startswith(("=", "+", "-", "@")) else v


def render(ctx, rows):
    b = io.StringIO()
    writer = csv.writer(b, quoting=csv.QUOTE_ALL)
    data = [flat(r) for r in rows]
    keys = [
        k
        for k in LABELS
        if k in ("id", "day", "title") or any(r.get(k) not in (None, "") for r in data)
    ]
    writer.writerow(["学校", "食堂", *[LABELS[k] for k in keys]])
    for r in data:
        writer.writerow(
            [safe(v) for v in (ctx.co, ctx.title, *(r.get(k) for k in keys))]
        )
    return b.getvalue()
