"""Pure rules for evidence, never payroll, entry approval or official meal accounting."""

from collections import Counter, defaultdict
from datetime import date, datetime, time, timedelta
import json
import re
from statistics import median_low

SLOTS = ("早餐", "早点", "午餐", "午点", "晚餐")
DIRECTIONS = ("入岗", "离岗")
STAFF = "教职工"
MEAL = "班级就餐"
TRIAL = "合成验证"
HOURS = ("08:05", "10:05", "11:35", "15:05", "17:05")
READY = "完成"
UNKNOWN = "待核实"
VALID = "已核实"
MATCH = "人数一致"
RETRY = "依据已变"
STALE = "记录或配置已变化，请刷新后重新核对。"


def check(ok, reason="请检查核验参数。"):
    if not ok:
        raise ValueError(reason)


def integer(v, lo, hi, label="数值"):
    check(type(v) is int and lo <= v <= hi, f"{label}应为 {lo} 至 {hi} 的整数。")
    return v


def text(value, size=140, optional=False):
    check(
        isinstance(value, str)
        and (optional or value.strip())
        and len(value) <= size
        and not re.search(r"[\x00-\x1f<>]|sk-[a-zA-Z0-9_-]{12,}|://", value),
        "请填写简短说明，勿使用链接、密钥、特殊符号或换行。",
    )
    return value.strip()


def clock(value):
    check(
        isinstance(value, str) and re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", value),
        "请填写 24 小时时间。",
    )
    return value


def minute(value):
    t = time.fromisoformat(clock(value))
    return t.hour * 60 + t.minute


def days_list(values):
    check(isinstance(values, list) and values, "请至少选择一个工作日。")
    return sorted({integer(i, 1, 7, "星期") for i in values})


def defaults():
    return dict(
        staff=False,
        meal=False,
        daily=5,
        monthly=100,
        keep=3,
        records=90,
        start="08:00",
        end="17:30",
        grace=5,
        debounce=90,
        min_score=90,
        fallback=False,
        weekdays=[1, 2, 3, 4, 5],
        service_days=[1, 2, 3, 4, 5],
        samples=3,
        interval=3,
        spread=1,
        cameras={},
        roster={},
        times={k: dict(start=h, duration=15, enabled=k != "晚餐") for k, h in zip(SLOTS, HOURS)},
    )


def rect(box):
    check(isinstance(box, list) and len(box) == 4, "请填写区域左、上、宽、高的百分比。")
    x, y, w, h = [integer(i, 0, 100, "区域百分比") for i in box]
    check(w > 0 and h > 0 and x + w <= 100 and y + h <= 100, "检测区域超出画面。")
    return [x, y, w, h]


def visible_area(area, masks):
    """Check the union, including overlapping privacy masks. A covered view is not an empty room."""
    x, y, w, h = area
    hidden = [0] * 100
    for left, top, width, height in masks:
        mask = ((1 << width) - 1) << left
        for index in range(top, top + height):
            hidden[index] |= mask
    crop = ((1 << w) - 1) << x
    return sum((crop & ~line).bit_count() for line in hidden[y : y + h]) / (w * h)


def policy(raw, points, groups):
    check(isinstance(raw, dict) and set(raw) == set(defaults()), "配置不完整，请刷新。")
    out = defaults()
    for k in ("staff", "meal", "fallback"):
        check(type(raw[k]) is bool)
        out[k] = raw[k]
    for k, lo, hi, label in (
        ("daily", 1, 1000, "日预算"),
        ("monthly", 1, 30000, "月预算"),
        ("keep", 0, 7, "示意图保留天数"),
        ("records", 7, 365, "记录保留天数"),
        ("grace", 0, 60, "宽限分钟"),
        ("debounce", 15, 600, "重复事件间隔"),
        ("min_score", 75, 100, "候选最低评分"),
        ("samples", 2, 6, "最少样本"),
        ("interval", 1, 30, "采集间隔"),
        ("spread", 0, 5, "波动人数"),
    ):
        out[k] = integer(raw[k], lo, hi, label)
    check(out["daily"] <= out["monthly"], "月预算不能低于日预算。")
    out["start"], out["end"] = clock(raw["start"]), clock(raw["end"])
    check(out["start"] != out["end"], "上下班时间不能相同。")
    for k in ("weekdays", "service_days"):
        out[k] = days_list(raw[k])
    slots = []
    check(isinstance(raw["times"], dict) and set(raw["times"]) == set(SLOTS))
    for slot, t in raw["times"].items():
        check(isinstance(t, dict) and type(t.get("enabled")) is bool)
        start = minute(t.get("start"))
        duration = integer(t.get("duration"), 2, 120, "核验时长")
        if t["enabled"]:
            check(
                duration >= (out["samples"] - 1) * out["interval"] + 1, f"{slot}时段太短，不能完成最少采样。"
            )
            check(
                start + duration <= 1440 and all(start >= b or start + duration <= a for a, b in slots),
                "核验时段不能跨日或重叠。",
            )
            slots.append((start, start + duration))
        out["times"][slot] = dict(start=t["start"], duration=duration, enabled=t["enabled"])
    check(not out["meal"] or slots, "请启用至少一个餐次。")
    check(isinstance(raw["cameras"], dict) and len(raw["cameras"]) <= 100)
    for cam, plan in raw["cameras"].items():
        check(cam in points and isinstance(plan, dict), "摄像头不可用，请移除失效关联。")
        kind = plan.get("scene")
        enabled = plan.get("enabled")
        check(kind in (STAFF, MEAL) and type(enabled) is bool)
        boxes = plan.get("masks")
        check(isinstance(boxes, list) and len(boxes) <= 12, "最多设置 12 个遮挡区。")
        p = dict(scene=kind, enabled=enabled, area=rect(plan.get("area")), masks=[rect(i) for i in boxes])
        check(min(p["area"][2:]) >= 8, "检测区域过小。")
        check(visible_area(p["area"], p["masks"]) >= 0.2, "遮挡后至少保留检测区域的 20%。")
        if kind == MEAL:
            check(plan.get("batch") in groups, "请关联本校有效班级。")
            p["batch"] = plan["batch"]
        else:
            check(plan.get("direction") in DIRECTIONS, "请选择专用通道方向。")
            p["direction"] = plan["direction"]
            p["from_time"], p["to_time"] = clock(plan.get("from_time")), clock(plan.get("to_time"))
            check(p["from_time"] != p["to_time"], "通道时段不能为全天。")
        out["cameras"][cam] = p
    for key, kind in (("staff", STAFF), ("meal", MEAL)):
        check(
            not out[key] or any(p["enabled"] and p["scene"] == kind for p in out["cameras"].values()),
            f"请先关联并启用{kind}摄像头。",
        )
    return out


def slot_at(cfg, now):
    if now.isoweekday() in cfg["service_days"]:
        m = now.hour * 60 + now.minute
        for slot, t in cfg["times"].items():
            if t["enabled"] and minute(t["start"]) <= m < minute(t["start"]) + t["duration"]:
                return slot
    return ""


def in_window(start, end, now):
    a, b = minute(start), minute(end)
    m = now.hour * 60 + now.minute
    return a <= m < b if a < b else m >= a or m < b


def shift_window(day, start, end):
    if not start or not end or start == end:
        return None
    a = datetime.combine(day, time.fromisoformat(clock(start)))
    b = datetime.combine(day, time.fromisoformat(clock(end)))
    return a, b if b > a else b + timedelta(days=1)


def staff_day(at, direction, yesterday, today):
    # Only an overnight assignment can own a departure after midnight.
    if yesterday and yesterday[1].date() == at.date() and direction == "离岗":
        bound = yesterday[1] + timedelta(hours=3)
        if today:
            bound = min(bound, today[0])
        if at <= bound:
            return at.date() - timedelta(days=1)
    return at.date()


def attendance(window, marks, leave, now, grace, conflict=False):
    first = min((at for at, mode in marks if mode == "入岗"), default=None)
    last = max((at for at, mode in marks if mode == "离岗"), default=None)

    def result(status, issue=False):
        return dict(arrival=first, departure=last, status=status, issue=issue)

    if conflict:
        return result("排班冲突", True)
    if leave:
        return result("请假有通行" if marks else "已请假", bool(marks))
    if not window:
        return result("非排班通行" if marks else "未排班", bool(marks))
    start, end = window
    slack = timedelta(minutes=grace)
    if last and (not first or first >= last):
        return result("进出不完整", True)
    if not first:
        return result("未见到岗", True) if now > start + slack else result("待到岗")
    if last and max(t for t, d in marks if d == "入岗") > last:
        last = None
    if first > start + slack:
        if now > end + slack and last and last < end - slack:
            return result("迟到且早退待核", True)
        return result("迟到待核", True)
    if now > end + slack:
        if not last:
            return result("未见离岗", True)
        if last < end - slack:
            return result("早退待核", True)
    return result("进出齐全" if last else "已见到岗")


def consensus(samples, cfg):
    """Only comparable looks at the same class. Never add overlapping camera views."""
    by_camera = defaultdict(list)
    for row in samples:
        if row["usable"]:
            by_camera[row["camera"]].append(row["count"])
    if not by_camera:
        return None, "画面待核" if samples else "暂无影像"
    counts = [median_low(vals) for vals in by_camera.values() if len(vals) >= cfg["samples"]]
    if not counts:
        return None, "样本不足"
    if any(max(vals) - min(vals) > cfg["spread"] for vals in by_camera.values()):
        return None, "人数波动"
    if len(set(counts)) > 1:
        return None, "点位冲突"
    agreed = counts[0]
    if any(abs(v - agreed) > cfg["spread"] for vals in by_camera.values() for v in vals):
        return None, "点位冲突"
    if any(len(v) >= cfg["samples"] and Counter(v)[agreed] * 2 <= len(v) for v in by_camera.values()):
        return None, "人数波动"
    return agreed, ""


def meal_state(samples, cfg, reported, conflict=False):
    count, note = consensus(samples, cfg)
    diff = count - reported if count is not None and reported is not None else None
    if conflict:
        status = "反馈冲突"
    elif note:
        status = note
    elif reported is None:
        status = "待教师填报"
    else:
        status = "人数差异" if diff else MATCH
    return dict(detected=count, difference=diff, status=status, issue=status != MATCH)


def day_value(s):
    check(isinstance(s, str) and re.fullmatch(r"\d{4}-\d\d-\d\d", s), "日期格式不正确。")
    return date.fromisoformat(s)


def answer(raw, scene, candidates=0):
    check(isinstance(raw, str) and 0 < len(raw) < 2048, "模型结果无法判读。")
    obj = json.loads(raw)
    check(
        isinstance(obj, dict) and obj.get("quality") in ("清晰", "模糊", "遮挡", "多人", "不确定"),
        "请检查画面质量。",
    )
    clean = dict(quality=obj["quality"])
    good = clean["quality"] == "清晰"
    if scene == MEAL:
        clean["count"] = integer(obj.get("count"), 0, 200, "人数") if good else None
    else:
        clean["index"] = integer(obj.get("index"), 0, candidates, "候选") if good else 0
        clean["score"] = integer(obj.get("score"), 0, 100, "评分") if clean["index"] else 0
    return clean
