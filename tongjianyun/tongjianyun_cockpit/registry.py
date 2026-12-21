"""School registers, sealed private evidence and opt-in public releases."""

import base64
import hashlib
import json
import struct

import frappe
from frappe.utils import getdate, today
from frappe.utils.file_manager import save_file
from tongjianyun.canteen_ops import common as c
from tongjianyun.tongjianyun_supervision import (
    directory,
    alarm_input,
    regional_board as board,
)
from .access import (
    ENTRY,
    GROUPS,
    JOBS,
    MODES,
    NOTICES,
    LEDGERS,
    context,
    encode,
    text,
    get_scoped,
    audit,
)

from . import forms

FIELDS = "name kind title person slot day modified owner state payload history"
ASSETS = ["场景模型", "供应商补充资料"]


def _glb(raw):
    c.require(
        len(raw) > 20
        and raw[:4] == b"glTF"
        and struct.unpack_from("<II", raw, 4) == (2, len(raw))
        and raw[16:20] == b"JSON",
        "请使用自包含 GLB 2.0 模型",
    )
    size = struct.unpack_from("<I", raw, 12)[0]
    scene = json.loads(raw[20 : 20 + size])
    c.require(
        not scene.get("extensionsUsed")
        and not scene.get("extensionsRequired")
        and len(scene.get("nodes", [])) <= 5000
        and sum(a["count"] for a in scene.get("accessors", [])) <= 5000000,
        "请使用轻量、无扩展的 GLB 模型",
    )

    def inspect(value):
        if isinstance(value, dict):
            c.require(
                not set(value) & {"uri", "extensions", "__proto__", "constructor"},
                "模型不可引用外部资源",
            )
            for v in value.values():
                inspect(v)
        if isinstance(value, list):
            for v in value:
                inspect(v)

    inspect(scene)
    return raw


def _attach(doc, encoded):
    c.require(isinstance(encoded, str) and len(encoded) < 11500000, "附件过大")
    raw = base64.b64decode(encoded, validate=True)
    if doc.kind == "场景模型":
        data = _glb(raw)
        suffix = ".glb"
    else:
        c.require(len(raw) <= 4194304, "请使用不超过 4 MB 的照片或扫描图")
        data = alarm_input.normalized(raw)
        suffix = ".jpg"
    f = save_file(
        "cockpit-" + frappe.generate_hash(length=18) + suffix,
        data,
        ENTRY,
        doc.name,
        is_private=1,
    )
    c.require(
        f.is_private
        and f.attached_to_doctype == ENTRY
        and f.attached_to_name == doc.name,
        "附件绑定失败",
    )
    return {"file": f.name, "digest": hashlib.sha256(data).hexdigest()}


def _content(doc):
    p = json.loads(doc.payload)
    c.require(p.get("file"), "没有附件")
    f = frappe.get_doc("File", p["file"])
    c.permission(
        f.is_private
        and f.attached_to_doctype == ENTRY
        and f.attached_to_name == doc.name
    )
    raw = f.get_content()
    if isinstance(raw, str):
        raw = raw.encode("utf-8")
    c.permission(hashlib.sha256(raw).hexdigest() == p["digest"])
    return base64.b64encode(raw).decode()


def view(d, public=False):
    data = json.loads(d.payload)
    values = {
        key: data.get(key, "")
        for key in (
            "note",
            "unit",
            "job",
            "mode",
            "level",
            "phone",
            "amount",
            "waste",
            "vendor",
            "end",
            "destroyer",
            "destroyed",
            "weight",
        )
    }
    if public:
        values = {"note": values["note"]}
    row = dict(
        id=d.name,
        kind=d.kind,
        title=d.title,
        day=str(d.day),
        image=bool(data.get("file")),
        **values,
    )
    if not public:
        row.update(
            attributes=data.get("attributes", {}),
            source=data.get("source", ""),
            stamp=data.get("stamp", ""),
            person=d.person,
            slot=d.slot,
            state=d.state,
            version=str(d.modified),
            history=[
                {k: h.get(k) for k in ("at", "by", "action")}
                for h in json.loads(d.history)
            ],
        )
    return row


def entries(ctx, kinds, **filters):
    return [
        view(d)
        for d in board._rows(
            ENTRY, dict(ctx.filters, kind=board._inside(kinds), **filters), FIELDS
        )
    ]


def _open_school(site):
    from tongjianyun.tongjianyun_supervision import geography

    co = frappe.db.get_value(c.CANTEEN, {"name": text(site), "disabled": 0}, "company")
    if co and not frappe.db.exists(geography.PROFILE, dict(company=co, disabled=1)):
        return co


def public_rows(site):
    co = _open_school(site)
    if not co:
        return []
    return [
        view(d, True)
        for d in board._rows(
            ENTRY,
            dict(company=co, canteen=site, kind=board._inside(NOTICES), state="已公示"),
            FIELDS,
        )
        if visible(d)
    ]


def visible(d):
    until = json.loads(d.payload).get("end")
    return not until or getdate(until) >= getdate()


@frappe.whitelist(allow_guest=True, methods=["GET"])
def public_image(site, key):
    co = _open_school(site)
    c.permission(
        co
        and frappe.db.exists(
            ENTRY,
            dict(
                name=text(key),
                company=co,
                canteen=site,
                state="已公示",
                kind=board._inside(NOTICES),
            ),
        )
    )
    doc = frappe.get_doc(ENTRY, key)
    c.permission(
        doc.state == "已公示"
        and doc.kind in NOTICES
        and visible(doc)
        and doc.company == co
        and doc.canteen == site
    )
    frappe.local.response_headers["Cache-Control"] = "private, no-store"
    return _content(doc)


@frappe.whitelist(methods=["POST"])
def attachment(site, key):
    ctx = context(site)
    doc = get_scoped(ctx, ENTRY, key)
    if doc.kind == "供应商补充资料":
        from .business import suppliers

        c.permission(
            {"vendors", "vendor_cert", "vendor_proof"} <= ctx.rights
            and json.loads(doc.payload).get("vendor") in suppliers(ctx)
        )
    elif doc.kind in NOTICES:
        c.permission(doc.state == "已公示" or "register" in ctx.rights)
    else:
        c.permission(
            doc.kind == "场景模型"
            and doc.state == "在用"
            or doc.kind in LEDGERS
            and "ledgers" in ctx.rights
            and ("ledger_media" in ctx.rights or "register" in ctx.rights)
        )
    directory._event("驾驶舱预览", doc.name, doc.kind, ctx.co)
    return _content(doc)


def _values(d, kind):
    values = {
        k: text(d.get(k, ""), 2000 if k == "note" else 140)
        for k in (
            "note",
            "unit",
            "job",
            "mode",
            "level",
            "phone",
            "amount",
            "waste",
            "vendor",
            "end",
            "destroyer",
            "destroyed",
            "weight",
        )
    }
    values["attributes"] = forms.validate(kind, d)
    if kind in GROUPS:
        c.require(
            values["job"] in JOBS and values["mode"] in MODES and d.get("person"),
            "请填写人员及职务、管理模式",
        )
    if kind == "反食品浪费登记":
        from .devices import number

        number(values["waste"], 0, number(values["amount"], 0.001, 1000000))
    if kind == "食品留样":
        from .devices import number

        number(values["weight"], 0.01, 100000)
        c.require(
            values["weight"] and d.get("person") and d.get("slot") and values["unit"],
            "请登记留样人、餐次、重量和留样时间",
        )
        c.require(
            bool(values["destroyer"]) == bool(values["destroyed"]),
            "销毁人及时间请一同填写",
        )
    return values


@frappe.whitelist(methods=["POST"])
def save(site, data, action="保存", key="", version="", image=""):
    directory._locked()
    ctx = context(site, "review" if action in ("公示", "退回") else "register")
    d = directory._object(data)
    kind = text(d.get("kind", ""))
    c.require(kind in GROUPS + NOTICES + LEDGERS + ASSETS, "无效登记类型")
    if kind in ASSETS:
        c.permission("manage" in ctx.rights)
    if kind in LEDGERS:
        c.permission("ledgers" in ctx.rights)
    if key:
        doc = get_scoped(ctx, ENTRY, key, True)
        c.require(
            doc.kind == kind and str(doc.modified) == version,
            "记录已变化，请刷新后重试",
        )
    else:
        c.require(action == "保存", "请先保存记录")
        doc = frappe.get_doc(
            dict(
                doctype=ENTRY,
                **ctx.filters,
                kind=kind,
                state="在用",
                history="[]",
                payload="{}",
            )
        )
    old = json.loads(doc.payload)
    if action == "保存":
        c.require(
            doc.state not in ("已公示", "已停用"), "请先撤下公示，停用记录不可覆盖"
        )
        values = _values(d, kind)
        if kind == "供应商补充资料":
            from .business import suppliers

            c.permission(
                {"vendor_cert", "vendors"} <= ctx.rights
                and values["vendor"] in suppliers(ctx)
                and (not key or old["vendor"] == values["vendor"])
            )
        if kind == "反食品浪费登记":
            duplicate = [
                r
                for r in entries(ctx, [kind], day=getdate(d.get("day")), state="在用")
                if r["id"] != key
                and (
                    not r["slot"]
                    or not d.get("slot")
                    or r["slot"] == text(d.get("slot", ""))
                )
            ]
            c.require(
                not duplicate, "已有同餐次或全日登记，请编辑原有记录，避免重复统计"
            )
        if kind in NOTICES:
            c.require(d.get("cleared") == 1, "请确认资料已脱敏并适合公开展示")
            from . import publication

            values["end"] = ""
            if d.get("source"):
                values.update(publication.verify(ctx, kind, d, d.get("day")))
                c.require(
                    not any(
                        r["id"] != key and r.get("source") == values["source"]
                        for r in entries(
                            ctx,
                            [kind],
                            day=getdate(d.get("day")),
                            state=("in", ["待审核", "已公示"]),
                        )
                    ),
                    "该来源已有待审核或在公示的资料，请在原记录中操作",
                )
            doc.state = "待审核"
        if kind == "场景模型":
            c.require(image, "请上传模型")
        c.require(
            d.get("day") and getdate(d["day"]) <= getdate(today()), "请选择有效日期"
        )
        doc.update(
            dict(
                title=text(d.get("title"), 140, True),
                day=getdate(d["day"]),
                person=text(d.get("person", "")),
                slot=text(d.get("slot", ""), 30),
            )
        )
        values["author"] = frappe.session.user
        if not key:
            doc.insert(ignore_permissions=True)
        if image:
            values.update(_attach(doc, image))
        elif old.get("file"):
            values.update(file=old["file"], digest=old["digest"])
        doc.payload = encode(values)
    elif action in ("退回", "公示"):
        c.require(kind in NOTICES and doc.state == "待审核", "仅可审核待审公示")
        c.permission(
            frappe.session.user not in (old.get("author"), doc.owner),
            "请由其他负责人独立复核",
        )
        if action == "公示" and old.get("source"):
            from . import publication

            publication.verify(ctx, kind, old, doc.day)
        doc.state = "已公示" if action == "公示" else "已退回"
    elif action == "撤下":
        c.require(kind in NOTICES and doc.state == "已公示", "状态有变化")
        doc.state = "已撤下"
    else:
        c.require(
            action == "停用" and kind not in NOTICES and doc.state == "在用", "无效操作"
        )
        doc.state = "已停用"
    history = json.loads(doc.history)
    history.append(
        dict(
            at=str(ctx.now),
            by=frappe.session.user,
            action=action,
            title=doc.title,
            before=old if old else None,
        )
    )
    doc.history = encode(history)
    doc.save(ignore_permissions=True)
    audit(ctx, "驾驶舱" + action, doc.name, kind)
    return doc.name
