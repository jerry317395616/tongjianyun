"""Authenticated, supervised phone collectors. Never issue device credentials to a browser."""

import re
import secrets
import time
from datetime import timedelta

import frappe
from frappe.rate_limiter import rate_limit
from frappe.utils import get_datetime, get_system_timezone, now_datetime

from tongjianyun.canteen_ops import common as c
from tongjianyun.tongjianyun_mobile import access as mobile
from tongjianyun.tongjianyun_patrol import capture as patrol_capture
from . import access as a, capture, rules as r, sources

DEVICE = "Tjy Visual Terminal"
MODES = {
    "code": "扫码考勤",
    "fixed": "视频考勤",
    "meal": "人数核验",
    "patrol": "现场巡检",
}
DIRECTIONS = ("入岗", "离岗")
TIMEOUT = timedelta(seconds=75)
LIFETIME = timedelta(hours=4)
PUBLIC_FIELDS = (
    "name terminal_label camera disabled channel_mode direction heartbeat started_at session_digest"
)


def _private(*fields):
    form = getattr(frappe.local, "form_dict", None)
    if form:
        for field in fields:
            form.pop(field, None)
    if getattr(frappe.local, "response_headers", None) is not None:
        frappe.local.response_headers["Cache-Control"] = "private, no-store"


def _online(row, now):
    return bool(
        not row.disabled
        and row.session_digest
        and row.heartbeat
        and row.started_at
        and now - get_datetime(row.heartbeat) < TIMEOUT
        and now - get_datetime(row.started_at) < LIFETIME
    )


def _devices(ctx):
    now = now_datetime()
    rows = frappe.get_all(
        DEVICE,
        filters=ctx.filters,
        fields=PUBLIC_FIELDS.split(),
        order_by="terminal_label",
    )
    return [
        dict(
            id=v.name,
            label=v.terminal_label,
            camera=v.camera,
            disabled=bool(v.disabled),
            mode=MODES.get(v.channel_mode, ""),
            direction=v.direction,
            last=v.heartbeat,
            online=_online(v, now),
        )
        for v in rows
    ]


def _patrol(ctx):
    try:
        p = a.patrol.context(ctx.id, "manage")
        return p.co == ctx.co and p.can["patrol"] and p.can["video"]
    except frappe.PermissionError:
        return False


def board(ctx, tab, first, last):
    c.permission(ctx.manage)
    devices = _devices(ctx)
    records = []
    can_patrol = _patrol(ctx)
    if tab == "captures":
        names = {v["camera"]: v["label"] for v in devices if v["camera"]}
        names.update({v["id"]: v["label"] for v in devices})
        names["self"] = "本人手机"
        filters = dict(**ctx.filters, day=["between", [first, last]], camera=["in", list(names)])
        for e in frappe.get_all(
            a.EVENT,
            filters=filters,
            fields=["captured", "scene", "camera", "direction", "state", "employee"],
            order_by="captured desc",
            limit_page_length=101,
        ):
            state = (
                "待核实"
                if e.state == r.READY and e.scene == r.STAFF and e.employee
                else ("未匹配" if e.state == r.READY and e.scene == r.STAFF else e.state)
            )
            records.append(
                dict(
                    at=str(e.captured),
                    device=names[e.camera],
                    mode=e.scene,
                    direction=e.direction,
                    state=state,
                )
            )
        if can_patrol and devices:
            for task in frappe.get_all(
                a.patrol.TASK,
                filters=filters,
                fields=["occurred_at", "camera", "state"],
                order_by="occurred_at desc",
                limit_page_length=101,
            ):
                records.append(
                    dict(
                        at=str(task.occurred_at),
                        device=names[task.camera],
                        mode="巡检",
                        direction="",
                        state=task.state,
                    )
                )
        records.sort(key=lambda row: row["at"], reverse=True)
    return dict(
        devices=devices,
        patrol=can_patrol,
        records=records[:100],
        more=len(records) > 100,
    )


def _device(ctx, device, lock=True):
    c.permission(isinstance(device, str) and 0 < len(device) <= 140)
    name = frappe.db.get_value(DEVICE, dict(**ctx.filters, name=device), "name", for_update=lock)
    c.permission(name, "请重新选择本校终端。")
    return frappe.get_doc(DEVICE, name, for_update=lock)


def _close(row):
    row.update(dict(session_digest="", gallery_digest=""))
    row.save(ignore_permissions=True)


@frappe.whitelist(methods=["POST"])
def manage(site, action, label="", zone="", device=""):
    a.directory._locked()
    ctx = a.context(site, "devices")
    if action == "register":
        c.require(
            isinstance(label, str) and re.fullmatch(r"[\w ·（）()\-.]{1,40}", label) and label.strip(),
            "请填写终端名称。",
        )
        c.require(
            not frappe.db.exists(DEVICE, dict(**ctx.filters, terminal_label=label.strip())),
            "本食堂已有同名终端。",
        )
        camera = a.register_camera(site, label.strip(), zone, "PHONE-" + secrets.token_hex(12))
        row = frappe.get_doc(
            dict(
                doctype=DEVICE,
                **ctx.filters,
                terminal_label=label.strip(),
                camera=camera,
            )
        )
        row.insert(ignore_permissions=True)
    else:
        c.require(action in ("disable", "enable", "stop"), "请检查终端操作。")
        row = _device(ctx, device)
        if action != "stop":
            row.disabled = int(action == "disable")
        _close(row)
    a.audit(
        ctx,
        {
            "register": "登记手机",
            "disable": "停用手机",
            "enable": "启用手机",
            "stop": "中止采集",
        }[action],
        row.name,
    )
    return row.name


def _employee(ctx, user):
    if not user or user in ("Administrator", "Guest"):
        return None
    people = frappe.get_all(
        "Employee",
        filters=dict(user_id=user, company=ctx.co, status="Active"),
        fields=["name", "date_of_joining", "relieving_date"],
        limit_page_length=2,
    )
    if len(people) == 1 and sources.employed(people[0], now_datetime().date()):
        return people[0].name


def shortcuts(ctx):
    if ctx.regional or ctx.school_only or not frappe.db.table_exists(DEVICE):
        return []
    modes = []
    if ctx.manager:
        try:
            visual = a.scope().get(ctx.id)
            if visual and visual.manage and visual.co == ctx.co:
                modes.extend(["code", "fixed", "meal"])
                if _patrol(visual):
                    modes.append("patrol")
        except frappe.PermissionError:
            pass
    if _employee(ctx, frappe.session.user):
        modes.append("self")
    return modes


def _personal(company, site):
    ctx = mobile.context(company, site)
    c.permission(not ctx.regional and not ctx.school_only)
    emp = _employee(ctx, frappe.session.user)
    c.permission(emp, "请先关联本校唯一有效的在职员工档案。")
    return ctx, emp


def _clock():
    return dict(epoch=int(time.time() * 1000), zone=get_system_timezone(), hour=now_datetime().hour)


@frappe.whitelist(methods=["POST"])
def personal_context(company, site):
    ctx, _ = _personal(company, site)
    return dict(clock=_clock(), title=ctx.site.canteen_name or site)


@frappe.whitelist(methods=["POST"])
def options(site):
    ctx = a.context(site, "phone")
    return dict(
        title=ctx.title,
        company=ctx.co,
        devices=[d for d in _devices(ctx) if not d["disabled"]],
        patrol=_patrol(ctx),
        clock=_clock(),
    )


def _staff_target(site, device, *, edit=False):
    if edit:
        a.directory._locked()
    ctx = a.context(site, "phone")
    c.permission({"rules", "cameras", "privacy"}.issubset(ctx.tabs))
    row = _device(ctx, device, lock=edit)
    c.require(
        not row.disabled and not _online(row, now_datetime()),
        "请先暂停采集，选择空闲且已启用的终端。",
    )
    point = a.points(ctx).get(row.camera)
    c.require(point and point.channel_id.startswith("PHONE-"), "请先核对手机点位。")
    doc, cfg = a.policy(ctx, edit)
    plan = cfg["cameras"].get(row.camera, {})
    c.require(
        not plan or plan["scene"] == r.STAFF,
        "此点位已用于就餐核验，请另选教职工专用终端。",
    )
    return ctx, row, doc, cfg


@frappe.whitelist(methods=["POST"])
def staff_setup(site, device):
    """Only fetch the school roster when a manager explicitly opens setup."""
    _private()
    ctx, row, doc, cfg = _staff_target(site, device)
    day = now_datetime().date()
    current = cfg["cameras"].get(row.camera, {})
    valid = set(capture._refs(ctx, cfg, day).values())
    people = [
        dict(
            id=emp,
            label=p.employee_name or emp,
            until=cfg["roster"].get(emp, {}).get("until", ""),
            valid=emp in valid,
        )
        for emp, p in a.employees(ctx).items()
        if sources.employed(p, day)
    ]
    points = a.points(ctx)
    shared = [
        f"{points[k].point_label}（{v['scene']}）"
        for k, v in cfg["cameras"].items()
        if k != row.camera
        and k in points
        and v["enabled"]
        and (v["scene"] == r.STAFF or cfg["meal"])
    ]
    return dict(
        device=row.terminal_label,
        revision=doc.revision if doc else "",
        today=str(day),
        latest=str(day + timedelta(days=365)),
        people=people,
        limit=capture.v.MAX_REFS,
        enabled=cfg["staff"],
        shared=shared,
        direction=current.get("direction", ""),
        start=current.get("from_time", "06:00"),
        end=current.get("to_time", "21:00"),
        area=current.get("area", [0, 0, 100, 100]),
        masks=current.get("masks", []),
        daily=cfg["daily"],
        monthly=cfg["monthly"],
        service=capture.provider.ready(),
    )


@frappe.whitelist(methods=["POST"])
def configure_staff(site, device, revision, action, data):
    """Reuse Desk validation/audit. Mobile can change only this phone and the explicit staff approval."""
    _private("data")
    ctx, row, doc, cfg = _staff_target(site, device, edit=True)
    c.require((doc.revision if doc else "") == revision, r.STALE)
    values = a.parse(data, 2000)
    if action in ("grant", "withdraw"):
        emp = values.get("employee")
        c.permission(
            isinstance(emp, str)
            and sources.employed(a.employees(ctx).get(emp), now_datetime().date())
        )
        if action == "withdraw":
            c.require(values.get("withdraw") is True, "请确认撤回本人的授权。")
            a.authorize(site, revision, emp, withdraw=1)
        else:
            c.require(
                values.get("confirm") is True, "请先核实本人单独同意与云端传输授权。"
            )
            a.authorize(
                site,
                revision,
                emp,
                proof=values.get("proof"),
                until=values.get("until"),
                confirm="已核实本人单独同意与云端传输授权",
            )
    else:
        c.require(action == "enable", "请核对设置操作。")
        c.require(
            1
            <= len(capture._refs(ctx, cfg, now_datetime().date()))
            <= capture.v.MAX_REFS,
            "请先核实有效的在职教职工授权名单。",
        )
        old = cfg["cameras"].get(row.camera, {})
        cfg["cameras"][row.camera] = dict(
            scene=r.STAFF,
            enabled=True,
            direction=values.get("direction"),
            from_time=values.get("start"),
            to_time=values.get("end"),
            area=old.get("area", [0, 0, 100, 100]),
            masks=old.get("masks", []),
        )
        cfg["staff"] = True
        a.save(site, revision, cfg, consent=values)
    return True


def _visual_check(ctx, camera, mode, now):
    doc, cfg = a.policy(ctx)
    scene = r.STAFF if mode == "fixed" else r.MEAL
    plan = cfg["cameras"].get(camera)
    if not plan or plan["scene"] != scene:
        use = "教职工" if mode == "fixed" else "班级就餐"
        return {}, [("cameras", f"请为该终端关联「{use}」用途")]
    summary = {}
    if scene == r.STAFF:
        summary.update(direction=plan["direction"], window=plan["from_time"] + " – " + plan["to_time"])
    active, issues = capture._eligibility(ctx, doc, cfg, camera, now)
    if active:
        _, slot, refs = active
        if not capture.provider.ready():
            issues.append(("usage", "DeepSeek 服务尚未就绪，请联系管理员检查配置"))
        else:
            cost = capture._estimate(slot, refs)
            stats = capture.meter.totals(ctx, now)
            if not capture.meter.available(cfg, stats, cost):
                issues.append(("privacy", "剩余核验预算不足以完成本次采集"))
    return summary, issues


def _patrol_check(ctx, point, now):
    c.permission(_patrol(ctx))
    policy, cfg, plan = patrol_capture._plan(point)
    if not policy:
        return [("patrol", "请在智能巡检中心为该点位启用巡检策略和检查规则")]
    if not patrol_capture.r.in_hours(plan, now):
        return [("patrol", "当前不在巡检时段内")]
    if not patrol_capture.budget.affordable(
        cfg,
        patrol_capture.budget.totals(ctx.co, now),
        patrol_capture.r.for_point(cfg, point.name, point.zone),
    ):
        return [("patrol", "当前巡检预算不足")]
    if not capture.provider.ready():
        return [("patrol", "巡检分析服务尚未就绪")]
    return []


@frappe.whitelist(methods=["POST"])
def preflight(site, device, mode):
    """Explain setup before activating a camera. Never return people, references or credentials here."""
    ctx = a.context(site, "phone")
    c.require(isinstance(mode, str) and mode in MODES, "请选择采集模式。")
    row = _device(ctx, device, lock=False)
    now = now_datetime()
    summary = {}
    issues = []
    if row.disabled or _online(row, now):
        issues.append(("devices", "终端已停用" if row.disabled else "终端正在使用，请先暂停原会话或更换终端"))
    elif mode != "code":
        point = a.points(ctx).get(row.camera)
        if not point or not point.channel_id.startswith("PHONE-"):
            issues.append(("devices", "终端点位已停用或关联失效"))
        elif mode == "patrol":
            issues = _patrol_check(ctx, point, now)
        else:
            summary, issues = _visual_check(ctx, row.camera, mode, now)
    return dict(**summary, clock=_clock(), issues=[dict(page=k, message=v) for k, v in issues])


def _plan(ctx, row):
    if row.channel_mode == "code":
        return {}
    p = a.patrol.valid_point(row.camera, True)
    c.permission(p.company == ctx.co and p.canteen == ctx.id and p.channel_id.startswith("PHONE-"))
    if row.channel_mode == "patrol":
        c.permission(_patrol(ctx))
        info = patrol_capture._poll(p, row.camera, "就绪")
        c.require(
            info.get("active") and not info["paused"],
            "请检查智能巡检中心的点位策略、时段和预算。",
        )
        channel = patrol_capture._channel(p)
        now = now_datetime()
        for field, key, spacing in (
            ("periodic_at", "wait", "interval"),
            ("motion_at", "motion_wait", "motion_gap"),
        ):
            last = channel.get(field)
            info[key] = (
                max(0, int(info["plan"][spacing] - (now - get_datetime(last)).total_seconds() + 0.999))
                if last
                else 0
            )
        return info
    _, cfg = a.policy(ctx, True)
    plan = cfg["cameras"].get(row.camera)
    scene = r.STAFF if row.channel_mode == "fixed" else r.MEAL
    c.require(
        plan and plan["scene"] == scene and plan["enabled"],
        "请在视觉核验中心为该手机点位配置并启用对应场景。",
    )
    if scene == r.STAFF:
        c.require(
            row.direction == plan["direction"],
            "当前点位仅允许" + plan["direction"] + "，请切换方向或点位。",
        )
    info = capture._poll(ctx, row.camera, "在线")
    if not info["enabled"]:
        _, issues = _visual_check(ctx, row.camera, row.channel_mode, now_datetime())
        frappe.throw("。".join(message for _, message in issues) or "点位状态发生变化，请重新检查。")
    if scene == r.STAFF:
        refs = capture._refs(ctx, cfg, now_datetime().date())
        people = a.employees(ctx)
        from .media import choices

        info["retention"] = choices(cfg, refs.values(), now_datetime().date())
        info["people"] = [dict(ref=k, id=refs[k], label=people[refs[k]].employee_name) for k in info["refs"]]
    return info


def _session(ctx, device, token):
    row = _device(ctx, device)
    c.permission(
        _online(row, now_datetime())
        and row.actor == ctx.user
        and isinstance(token, str)
        and secrets.compare_digest(row.session_digest, a.key(token, frappe.session.sid)),
        "终端已停止、超时或停用，请重新启动。",
    )
    return row


@frappe.whitelist(methods=["POST"])
def start(site, device, mode, direction="", consent=0):
    _private()
    ctx = a.context(site, "phone")
    c.require(isinstance(mode, str) and mode in MODES, "请选择采集模式。")
    c.require(mode == "code" or str(consent) == "1", "请先确认采集范围、告知和授权。")
    row = _device(ctx, device)
    now = now_datetime()
    c.permission(
        not row.disabled and not _online(row, now),
        "终端正在使用或已停用，请先在设备管理中确认状态。",
    )
    if mode in ("code", "fixed"):
        c.require(direction in DIRECTIONS, "请指定入岗或离岗。")
    token = secrets.token_hex(32)
    row.update(
        dict(
            actor=ctx.user,
            channel_mode=mode,
            direction=direction if mode in ("fixed", "code") else "",
            heartbeat=now,
            started_at=now,
            session_digest=a.key(token, frappe.session.sid),
            gallery_digest="",
        )
    )
    plan = _plan(ctx, row)
    row.save(ignore_permissions=True)
    a.audit(ctx, "启动" + MODES[mode], device, row.direction)
    return dict(token=token, plan=plan, clock=_clock())


@frappe.whitelist(methods=["POST"])
def heartbeat(site, device, token, stop=0):
    _private("token")
    ctx = a.context(site, "phone")
    row = _session(ctx, device, token)
    if str(stop) == "1":
        _close(row)
        a.audit(ctx, "暂停采集", device)
        return {}
    plan = _plan(ctx, row)
    row.heartbeat = now_datetime()
    row.save(ignore_permissions=True)
    return dict(**plan, clock=_clock())


def _recent(ctx, emp, direction, now, cfg):
    return frappe.db.exists(
        a.EVENT,
        dict(
            **ctx.filters,
            scene=r.STAFF,
            employee=emp,
            direction=direction,
            state=r.READY,
            captured=[">=", now - timedelta(seconds=cfg["debounce"])],
        ),
    )


def _record(ctx, emp, direction, method, device, nonce):
    _, cfg = a.policy(ctx, True)
    now = now_datetime()
    key = a.key(ctx.co, ctx.id, method, nonce)
    if frappe.db.exists(a.EVENT, dict(request_id=key)) or _recent(ctx, emp, direction, now, cfg):
        return dict(status="刚刚已登记，请勿重复操作", repeat=True)
    frappe.get_doc(
        dict(
            doctype=a.EVENT,
            **ctx.filters,
            request_id=key,
            day=now.date(),
            scene=r.STAFF,
            camera=device,
            employee=emp,
            direction=direction,
            captured=now,
            state=r.READY,
            result=a.encode(dict(method=method, note="仅为签到申请，须由其他负责人核实。")),
        )
    ).insert(ignore_permissions=True)
    return dict(status="已登记，待负责人核实")


@frappe.whitelist(methods=["POST"])
@rate_limit(limit=180, seconds=60)
def personal(company, site, direction, action):
    _private()
    ctx, emp = _personal(company, site)
    c.require(direction in DIRECTIONS and action in ("code", "sign"), "请选择签到方式及方向。")
    if action == "sign":
        return _record(ctx, emp, direction, "本人签到", "self", secrets.token_hex(16))
    import pyqrcode

    a.policy(ctx, True)
    code = secrets.token_hex(5).upper()
    key = "tjy-code:" + a.key(ctx.co, site, direction, code)
    current = "tjy-card:" + a.key(ctx.co, site, emp)
    frappe.cache.set_value(key, (emp, frappe.session.user), expires_in_sec=60)
    frappe.cache.set_value(current, key, expires_in_sec=60)
    return dict(code=code, matrix=pyqrcode.create("TJY-" + code, error="M").code, ttl=60)


@frappe.whitelist(methods=["POST"])
@rate_limit(limit=90, seconds=60)
def scan(site, device, token, code):
    _private("token", "code")
    ctx = a.context(site, "phone")
    row = _session(ctx, device, token)
    c.permission(row.channel_mode == "code")
    c.require(isinstance(code, str) and re.fullmatch("[A-F0-9]{10}", code), "请核对动态码。")
    a.policy(ctx, True)
    key = "tjy-code:" + a.key(ctx.co, site, row.direction, code)
    identity = frappe.cache.get_value(key, use_local_cache=False)
    error = "动态码无效、已使用或已过期，请检查学校和入离岗方向。"
    c.require(identity, error)
    emp, user = identity
    current = "tjy-card:" + a.key(ctx.co, site, emp)
    c.require(
        frappe.cache.get_value(current, use_local_cache=False) == key
        and _employee(ctx, user) == emp
        and frappe.db.get_value("User", user, "enabled"),
        error,
    )
    result = _record(ctx, emp, row.direction, "动态码", row.name, key)
    frappe.cache.delete_value(key)
    frappe.cache.delete_value(current)
    return result


@frappe.whitelist(methods=["POST"])
def submit(site, device, token, packet):
    _private("token", "packet")
    ctx = a.context(site, "phone")
    row = _session(ctx, device, token)
    c.permission(row.channel_mode != "code")
    data = a.parse(packet, 6 * 1024 * 1024)
    point = a.patrol.valid_point(row.camera, True)
    c.permission(
        point.company == ctx.co and point.canteen == ctx.id and point.channel_id.startswith("PHONE-")
    )
    if row.channel_mode == "patrol":
        c.permission(_patrol(ctx))
        c.require(data.get("kind") in ("定时", "变化", "复拍", "手动"), "巡检任务类型无效。")
        times = patrol_capture._times(data.get("at"), now_datetime())
        c.require(
            now_datetime() - times[0] < timedelta(seconds=60)
            and times[0] >= get_datetime(row.started_at) - timedelta(seconds=1)
            and times[-1] <= now_datetime(),
            "采集时间已失效。",
        )
        result = patrol_capture._upload(point, row.camera, data)
        return dict(status="巡检已接收，等待分析", repeat=result["duplicate"])
    _, cfg = a.policy(ctx, True)
    plan = cfg["cameras"].get(row.camera)
    c.require(
        capture._at(data.get("at"), now_datetime()) >= get_datetime(row.started_at) - timedelta(seconds=1),
        "请重新采集本次会话的画面。",
    )
    kind = r.STAFF if row.channel_mode == "fixed" else r.MEAL
    c.permission(
        plan
        and plan["scene"] == kind
        and data.get("scene") == kind
        and (kind == r.MEAL or row.direction == plan["direction"])
    )
    if kind == r.STAFF:
        from . import media

        mode, frames = media.validate(data, ctx, cfg)
        gallery = data.get("gallery")
        c.require(
            isinstance(gallery, dict)
            and 0 < len(gallery) <= 60
            and all(isinstance(v, str) and len(v) <= 80000 for v in gallery.values()),
            "参考清单无效。",
        )
        fingerprint = a.key(sorted(gallery.items()))
        if row.gallery_digest:
            c.permission(row.gallery_digest == fingerprint, "参考照片已变化，请重启终端。")
        else:
            row.gallery_digest = fingerprint
            row.save(ignore_permissions=True)
    result = capture._upload(ctx, row.camera, data)
    if result["repeated"]:
        return dict(status="本次已采集", repeat=True)
    key = a.key(ctx.co, ctx.id, row.camera, data["id"])
    event = frappe.db.get_value(
        a.EVENT,
        dict(**ctx.filters, request_id=key),
        ["name", "revision", "camera", "state", "employee", "captured", "result"],
        as_dict=True,
    )
    if not event or event.state != r.READY:
        return dict(status="分析未完成，请人工核对", issue=True)
    if kind == r.MEAL:
        return dict(status="轮廓已分析，请核实人数")
    if not event.employee or frappe.parse_json(event.result).get("quality") != "清晰":
        return dict(status="未可靠匹配，请走扫码或人工核实", issue=True)
    people = a.employees(ctx)
    person = people.get(event.employee)
    score = frappe.parse_json(event.result).get("score")
    now = now_datetime()
    recent = frappe.db.exists(
        a.EVENT,
        dict(
            **ctx.filters,
            scene=r.STAFF,
            employee=event.employee,
            direction=row.direction,
            state=r.READY,
            name=["!=", event.name],
            captured=[
                "between",
                [get_datetime(event.captured) - timedelta(seconds=cfg["debounce"]), event.captured],
            ],
        ),
    )
    saved = "仅结果"
    failed = False
    if mode != "off" and not recent:
        frappe.db.savepoint("keep_evidence")
        try:
            if media.keep(ctx, event, data, mode, frames):
                saved = "照片及视频已保存" if frames else "照片已保存"
            else:
                failed = True
        except Exception:
            frappe.db.rollback(save_point="keep_evidence")
            failed = True
        if failed:
            saved = "影像未保存，请核对授权及存储"
    today = frappe.get_all(
        a.EVENT,
        filters=dict(**ctx.filters, scene=r.STAFF, state=r.READY, day=now.date(), employee=["is", "set"]),
        fields=["employee"],
        distinct=True,
        order_by="",
    )
    return dict(
        status="重复通行，未重复保存" if recent else "已采集，候选待核实 · " + saved,
        repeat=bool(recent),
        issue=failed,
        label=person.employee_name if person else "",
        captured=str(event.captured)[:19],
        score=score,
        total=len(today),
    )
