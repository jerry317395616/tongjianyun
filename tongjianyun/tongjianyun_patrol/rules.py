"""Deterministic patrol policy and decision rules. No network, identity or framework dependency."""

import json
import re
from decimal import Decimal
from zoneinfo import ZoneInfo

MODEL = "deepseek-flash"
UNIT = 100_000_000  # one hundred millionth of one yuan. No floating point in the budget ledger.
CAPTURES = ("定时", "变化", "手动")
SINGLE = ("日报", "周报", "问答")
CROSS = "跨校问答"
TEXT = (*SINGLE, CROSS)
MODES = (*CAPTURES, "图片测试", "整改对比", *TEXT)
ACTIVE = ("待采集", "待复拍", "排队中", "分析中")
RISKS = ("一般", "重要", "高风险")
VERDICTS = ("正常", "疑似", "无法判断", "不适用")
PERSONAL = frozenset(("no_hat", "no_mask", "no_uniform", "smoking", "phone"))
BUILTINS = (
    ("no_hat", "未佩戴工作帽", "检查食品操作人员是否佩戴厨师帽或发网。头部被遮挡时无法判断。"),
    ("no_mask", "未佩戴口罩", "检查食品操作人员口罩是否遮住口鼻。背对镜头或看不清口鼻时无法判断。"),
    ("no_uniform", "未穿工作服", "检查食品操作人员是否穿着工作服。不要猜测身份。"),
    (
        "rodent",
        "鼠患识别",
        "查看地面、墙角、货架附近是否有可辨认的老鼠。反光、阴影、模糊小黑点无法判断。",
    ),
    ("smoking", "厨房吸烟", "核查是否有手持香烟靠近嘴或吸烟动作。蒸汽本身不能判为吸烟。"),
    ("phone", "操作食品时使用手机", "检查是否有正在加工食品的人员同时手持使用手机。"),
    ("bin_open", "垃圾桶未盖", "检查闲置的垃圾桶是否敞开。正在投放时无需预警。"),
    ("on_floor", "食材落地存放", "观察食材或盛放容器是否直接放在地上。排除货架和垫板。"),
    ("hygiene", "环境卫生异常", "检查有无明显垃圾、残渣堆积、地面积水，排除正常倒影。"),
    ("exposed", "食品防护异常", "检查是否存在可见的食品污染风险。仅有容器敞开不足以判断。"),
)
PRIORITY = {"rodent", "smoking"}


def defaults():
    return dict(
        daily=10,
        monthly=200,
        keep_days=7,
        reports=False,
        cross_reports=False,
        alert_users=[],
        repeat_minutes=15,
        notify=["高风险", "预算", "离线"],
        cameras={},
        rules=[
            dict(
                id=k,
                title=t,
                prompt=p,
                risk="高风险" if k in PRIORITY else "一般",
                enabled=k in ("no_hat", "no_mask", "rodent"),
                recheck=True,
                zones="",
            )
            for k, t, p in BUILTINS
        ],
    )


def camera_defaults():
    return dict(
        enabled=False,
        start="06:00",
        end="18:00",
        interval=120,
        motion=True,
        local_motion=False,
        change=5,
        motion_gap=20,
        quiet=3,
        crop=[0, 0, 100, 100],
        masks=[],
        rule_ids=[],
    )


def check(condition, message="请核对巡检设置。"):
    if not condition:
        raise ValueError(message)


def integer(v, lo, hi):
    check(type(v) is int and lo <= v <= hi, f"请输入 {lo} 至 {hi} 的整数。")
    return v


def switch(v):
    check(type(v) is bool)
    return v


def field(v, size, optional=False):
    check(
        isinstance(v, str)
        and len(v) <= size
        and (optional or v.strip())
        and not re.search(r"[<>\x00-\x1f]|://|sk-[a-zA-Z0-9_-]{12,}", v),
        f"请使用 {size} 字以内的普通文字，请勿包含链接或密钥。",
    )
    return v.strip()


def strings(items, n, size=140):
    check(isinstance(items, list) and len(items) <= n)
    valid = [field(v, size) for v in items]
    check(len(valid) == len(set(valid)), "存在重复选项。")
    return valid


def normalize_rule(item):
    check(isinstance(item, dict))
    key = field(item.get("id"), 40)
    check(re.fullmatch("[a-z][a-z0-9_]{0,39}", key), "规则编号无效。")
    risk = item.get("risk")
    check(risk in RISKS and (key not in PRIORITY or risk == "高风险"), "鼠患与吸烟须保持高风险提醒。")
    return dict(
        id=key,
        title=field(item.get("title"), 30),
        prompt=field(item.get("prompt"), 180),
        risk=risk,
        enabled=switch(item.get("enabled")),
        recheck=switch(item.get("recheck")),
        zones=field(item.get("zones", ""), 120, True),
    )


def rect(v):
    check(isinstance(v, list) and len(v) == 4, "请按左、上、右、下填写百分比。")
    left, top, right, bottom = [integer(x, 0, 100) for x in v]
    check(left < right and top < bottom, "请核对画面区域的左上角与右下角。")
    return [left, top, right, bottom]


def strategy(raw, ids):
    check(isinstance(raw, dict))
    x = {**camera_defaults(), **raw}
    check(
        all(
            isinstance(x[k], str) and re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", x[k])
            for k in ["start", "end"]
        ),
        "请核对时段。",
    )
    check(isinstance(x["masks"], list) and len(x["masks"]) <= 8, "最多设置 8 个遮挡区。")
    rules = strings(x["rule_ids"], 16, 40)
    check(set(rules) <= ids, "摄像头选用的规则不存在。")
    return dict(
        enabled=switch(x["enabled"]),
        start=x["start"],
        end=x["end"],
        interval=integer(x["interval"], 10, 3600),
        motion=switch(x["motion"]),
        local_motion=switch(x["local_motion"]),
        change=integer(x["change"], 1, 100),
        motion_gap=integer(x["motion_gap"], 10, 3600),
        quiet=integer(x["quiet"], 1, 12),
        crop=rect(x["crop"]),
        masks=[rect(v) for v in x["masks"]],
        rule_ids=rules,
    )


def for_point(config, key, zone):
    which = config["cameras"].get(key, {}).get("rule_ids", [])
    return [
        r
        for r in config["rules"]
        if r["enabled"]
        and (not which or r["id"] in which)
        and (not r["zones"] or zone in re.split(r"[\s,，、]+", r["zones"]))
    ]


def normalize(raw, cameras):
    check(isinstance(raw, dict))
    v = {**defaults(), **raw}
    check(isinstance(v["rules"], list) and 1 <= len(v["rules"]) <= 16, "每校最多 16 条检查规则。")
    rules = [normalize_rule(r) for r in v["rules"]]
    ids = {x["id"] for x in rules}
    check(len(ids) == len(rules) == len({x["title"] for x in rules}), "规则名称或编号重复。")
    notify = strings(v["notify"], 6)
    check(set(notify) <= {"一般", "重要", "高风险", "预算", "离线", "待核查"})
    check(
        isinstance(v["cameras"], dict) and set(v["cameras"]) <= set(cameras), "请仅配置本校已登记的点位。"
    )
    conf = dict(
        daily=integer(v["daily"], 1, 100000),
        monthly=integer(v["monthly"], 1, 1000000),
        keep_days=integer(v["keep_days"], 1, 30),
        repeat_minutes=integer(v["repeat_minutes"], 0, 180),
        reports=switch(v["reports"]),
        cross_reports=switch(v["cross_reports"]),
        alert_users=strings(v["alert_users"], 16),
        notify=notify,
        rules=rules,
        cameras={k: strategy(s, ids) for k, s in v["cameras"].items()},
    )
    for key, st in conf["cameras"].items():
        if st["enabled"]:
            check(for_point(conf, key, cameras[key]), "已启用的点位至少要有一条适用的检查规则。")
    return conf


def in_hours(plan, when):
    # Equal endpoints mean continuous service. Overnight ranges wrap midnight.
    start, end, now = plan["start"], plan["end"], when.strftime("%H:%M")
    return start <= now < end if start < end else now >= start or now < end


def peak(when, tz="Asia/Shanghai", holidays=()):
    dt = when.replace(tzinfo=ZoneInfo(tz)).astimezone(ZoneInfo("Asia/Shanghai"))
    return (
        dt.weekday() < 5
        and dt.date().isoformat() not in holidays
        and (9 <= dt.hour < 12 or 14 <= dt.hour < 18)
    )


def cost(inp, cached, out, busy):
    check(0 <= cached <= inp and out >= 0)
    return (2 * cached + (inp - cached) * 100 + 400 * out) * (2 if busy else 1)


def yuan(amount):
    return float(Decimal(str(amount or 0)) / UNIT)


def reserve(text, count, limit):
    # Conservative input byte count plus room for message framing. Never rely on a cache hit.
    return cost(len(text.encode("utf-8")) + 1024 * count + 512, 0, limit, True)


def bounded_text(text, limit):
    check(
        isinstance(text, str)
        and 0 < len(text.strip()) <= limit
        and not re.search(r"[\x00-\x08]|sk-[a-zA-Z0-9_-]{12,}", text),
        "模型返回格式不完整。",
    )
    return text.strip()


def parse(text, rules, *, review=False):
    """Fail closed for missing, duplicated, unexpected or non-enumerated checks."""
    obj = json.loads(text)
    check(isinstance(obj, dict) and isinstance(obj.get("checks"), list))
    rows = {}
    for result in obj["checks"]:
        check(isinstance(result, dict))
        k = result.get("id")
        check(isinstance(k, str) and k not in rows and result.get("status") in VERDICTS)
        check(result["status"] != "不适用" or k in PERSONAL, "仅人员检查可标为不适用。")
        rows[k] = dict(
            id=k,
            status=result["status"],
            reason=bounded_text(result.get("reason"), 200),
            advice=bounded_text(result.get("advice") or "请现场核实", 200),
        )
        if review and result["status"] == "疑似":
            # The first photo is context. Preserve only evidence seen again in a specific later photo.
            frame = result.get("frame")
            if type(frame) is int and frame in (2, 3):
                rows[k]["frame"] = frame
            else:
                rows[k].update(
                    status="无法判断", reason="未标明可确认的复拍证据图。", advice="请逐张核对三张图片。"
                )
    check(set(rows) == {r["id"] for r in rules}, "模型返回的检查项不完整。")
    return [rows[r["id"]] for r in rules]


def decisions(rules, rows, previous=None):
    """A conflicting recheck stays visible to staff. Never silently erase an initial concern."""
    prior = {r["id"]: r["status"] for r in previous or ()}
    emit, more, uncertain = [], False, False
    for row, rule in zip(rows, rules, strict=True):
        state = row["status"]
        if state == "疑似":
            if rule["risk"] == "高风险" or not rule["recheck"] or previous:
                emit.append(rule["id"])
            if rule["recheck"] and not previous:
                more = True
        elif state == "无法判断" or prior.get(rule["id"]) == "疑似":
            uncertain = True
            if not previous:
                more = True
    return emit, more, uncertain
