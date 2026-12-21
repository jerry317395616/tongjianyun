"""School review queue. The public payload is explicit, private and versioned."""

import base64
from datetime import timedelta
import hashlib
import json
import frappe
from frappe.utils import getdate
from frappe.utils.file_manager import save_file
from tongjianyun.canteen_ops import common as c
from tongjianyun.tongjianyun_supervision import (
    directory,
    alarm_input,
    companions,
    regional_board as board,
)
from tongjianyun.tongjianyun_school import registers
from tongjianyun.tongjianyun_cockpit.access import encode, text
from . import access as a, sources

MEDIA = {
    "food": ["菜品照片"],
    "samples": ["留样照片"],
    "visits": ["陪餐照片"],
    "receipt": ["收货照片", "收货视频", "验收人照片"],
    "cert": ["资质公示副本"],
}
AUDIENCE = ("本校家长", "家委会")
SIZE = 6 * 1024 * 1024


def stamp(value):
    return hashlib.sha256(
        json.dumps(value, ensure_ascii=False, default=str, sort_keys=True).encode()
    ).hexdigest()


def _shape(ctx, kind, first, last, payload):
    start = a.day(first)
    end = a.day(last) if kind in a.RANGE else start
    c.require(start <= end <= start + timedelta(days=365), "公示期限最长 366 天")
    if kind not in ("child", "committee", "notice", "live", "env"):
        c.require(start <= ctx.today, "只能公示已有业务日期")
    if kind in ("live", "committee", "env", "child"):
        c.require(end >= ctx.today, "结束日期已过")
    if kind == "market":
        c.require((end - start).days <= 6, "市场参考价有效期最多 7 天")
    if kind == "cert":
        c.require(end == start, "资质按核对当日公示")
    if kind == "live":
        from datetime import time

        hours = [text(payload.get(k), 5, True) for k in ("opens", "closes")]
        try:
            start_time, end_time = map(time.fromisoformat, hours)
        except ValueError:
            frappe.throw("请核对开放时段")
        c.require(
            start_time < end_time and all(len(s) == 5 and s[2] == ":" for s in hours),
            "开放时段须在同一天",
        )
    return start, end


def _input(kind, value):
    allowed = {
        "counts": ["people"],
        "live": ["subject", "opens", "closes"],
        "market": ["subject", "rate", "source"],
        "committee": ["subject"],
        "child": ["subject", "title", "slot", "body"],
        "notice": ["title", "body"],
    }
    obj = directory._object(value)
    return {k: text(obj.get(k, ""), 600) for k in allowed.get(kind, [])}


def _preview(ctx, kind, start, end, form):
    rows = sources.build(ctx, kind, start, end, form)
    c.require(len(rows) <= 2000, "请拆分过多的公示内容")
    return sorted(rows, key=encode)


def _options(rows):
    return {r["ref"]: r["ref"] + " · " + r["title"] for r in rows if r.get("ref")}


@frappe.whitelist(methods=["GET"])
def options():
    schools = a.managed()
    c.permission(bool(schools))
    return dict(
        schools={
            co: {site: v.canteen_name or site for site, v in values.items()}
            for co, values in schools.items()
        },
        today=str(getdate()),
        ranged=sorted(a.RANGE),
        media=MEDIA,
    )


@frappe.whitelist(methods=["GET"])
def choices(company, canteen, kind):
    return sources.choices(a.staff(company, canteen, kind), kind)


@frappe.whitelist(methods=["POST"])
def preview(company, canteen, kind, first, last, form):
    ctx = a.staff(company, canteen, kind)
    params = _input(kind, form)
    start, end = _shape(ctx, kind, first, last, params)
    rows = _preview(ctx, kind, start, end, params)
    return dict(
        rows=rows,
        refs=_options(rows),
        stamp=stamp([params, rows, str(start), str(end)]),
    )


def _original(ctx, kind, ref):
    c.permission(kind in ("food", "samples", "visits", "receipt"))
    if kind == "food":
        return base64.b64decode(registers.photo(ctx.co, ctx.id, "mealphoto", ref))
    dt = {"samples": c.SAMPLE, "visits": c.COMPANION, "receipt": c.RECEIVING}[kind]
    filters = dict(ctx.filters, docstatus=1)
    filters["purchase_receipt" if kind == "receipt" else "name"] = ref
    links = frappe.get_all(dt, filters=filters, fields=["name", "photo"])
    c.require(
        len(links) == 1 and links[0].photo, "没有唯一的原始照片，请上传脱敏后的公示副本"
    )
    source = links[0]
    file = frappe.db.get_value(
        "File",
        dict(
            attached_to_doctype=dt,
            attached_to_name=source.name,
            file_url=source.photo,
            is_private=1,
        ),
        "name",
    )
    c.require(file, "原始照片关联不完整，请上传公示副本")
    return frappe.get_doc("File", file).get_content()


@frappe.whitelist(methods=["POST"])
def original(company, canteen, kind, first, ref):
    ctx = a.staff(company, canteen, kind)
    d = a.day(first)
    c.permission(text(ref, 140, True) in _options(_preview(ctx, kind, d, d, {})))
    raw = alarm_input.normalized(_original(ctx, kind, ref))
    directory._event("公示原图核对", ref, kind, company)
    return base64.b64encode(raw).decode()


def _save_files(doc, rows, attachments):
    c.require(
        isinstance(attachments, list) and len(attachments) <= 12,
        "每次最多上传 12 份影像",
    )
    refs = _options(rows)
    total = 0
    result = []
    for item in attachments:
        c.require(
            isinstance(item, dict) and item.get("label") in MEDIA.get(doc.kind, []),
            "请核对影像类别",
        )
        ref = text(item.get("ref", ""), 140)
        c.require((not refs and not ref) or ref in refs, "影像必须关联本次公示的单据")
        content = item.get("body")
        c.require(
            isinstance(content, str) and 0 < len(content) <= SIZE * 4 // 3,
            "请核对影像大小",
        )
        try:
            raw = base64.b64decode(content, validate=True)
        except ValueError:
            frappe.throw("影像读取失败")
        total += len(raw)
        c.require(total <= SIZE, "一批影像合计不能超过 6 MB")
        if item["label"] == "收货视频":
            mime = companions._mime(raw, "video")
            ext = "mp4" if mime == "video/mp4" else "webm"
        else:
            raw = alarm_input.normalized(raw)
            mime, ext = "image/jpeg", "jpg"
        f = save_file(
            f"school-view-{frappe.generate_hash(length=18)}.{ext}",
            raw,
            a.DT,
            doc.name,
            is_private=1,
        )
        c.require(
            f.attached_to_doctype == a.DT
            and f.attached_to_name == doc.name
            and f.is_private,
            "请核对公示副本归属",
        )
        result.append(
            dict(
                file=f.name,
                label=item["label"],
                ref=ref,
                mime=mime,
                digest=hashlib.sha256(raw).hexdigest(),
            )
        )
    c.require(
        doc.kind != "food" or (refs and set(refs) == {f["ref"] for f in result}),
        "每条晒饭记录须附已核对的菜品公示照片",
    )
    return result


def load_media(doc, index):
    try:
        i = int(index)
    except (TypeError, ValueError):
        frappe.throw("请选择有效图片或视频")
    items = json.loads(doc.payload).get("media", [])
    c.permission(0 <= i < len(items))
    item = items[i]
    f = frappe.get_doc("File", item["file"])
    c.permission(
        f.is_private
        and f.attached_to_doctype == a.DT
        and f.attached_to_name == doc.name
    )
    raw = f.get_content()
    c.permission(len(raw) <= SIZE and hashlib.sha256(raw).hexdigest() == item["digest"])
    directory._event("家校查阅影像", doc.name, item["label"], doc.company)
    return dict(mime=item["mime"], body=base64.b64encode(raw).decode())


@frappe.whitelist(methods=["POST"])
def submit(
    company,
    canteen,
    kind,
    first,
    last,
    form,
    audience,
    revision,
    attachments="[]",
    confirmed=0,
):
    directory._locked()
    ctx = a.staff(company, canteen, kind)
    params = _input(kind, form)
    start, end = _shape(ctx, kind, first, last, params)
    rows = _preview(ctx, kind, start, end, params)
    c.require(
        rows and revision == stamp([params, rows, str(start), str(end)]),
        "来源或公示内容变化，请重新预览",
    )
    c.require(str(confirmed) == "1", "须先核对公示内容及隐私处理")
    c.require(audience in AUDIENCE, "请选择授权范围")
    if kind == "child":
        audience = "本人监护人"
    if kind == "committee":
        audience = "校内管理"
    subject = params.get("subject", "")
    doc = frappe.get_doc(
        dict(
            doctype=a.DT,
            **ctx.filters,
            kind=kind,
            day=start,
            until=end,
            audience=audience,
            subject=subject,
            stage="待审核",
            payload="{}",
            history="[]",
        )
    )
    doc.insert(ignore_permissions=True)
    media = _save_files(doc, rows, frappe.parse_json(attachments))
    doc.payload = encode(dict(rows=rows, form=params, media=media, confirmed=True))
    a.log(doc, "提交审核")
    doc.save(ignore_permissions=True)
    directory._event("家校公示送审", doc.name, kind, company)
    return doc.name


def summary(ctx, row):
    mine = row.owner == frappe.session.user
    pending = row.stage == "待审核"
    return dict(
        key=row.name,
        kind=row.kind,
        title=ctx.kinds[row.kind],
        day=str(row.day),
        until=str(row.until),
        stage=row.stage,
        scope=row.audience,
        version=str(row.modified),
        owner=row.owner,
        review=bool(pending and ctx.manager and not mine),
        withdraw=bool(row.stage in ("待审核", "已发布") and (mine or ctx.manager)),
    )


@frappe.whitelist(methods=["GET"])
def desk(company, canteen, stage="", kind="", page=1):
    ctx = a.staff(company, canteen)
    filters = dict(ctx.filters, kind=board._inside(ctx.kinds))
    if kind:
        c.permission(kind in ctx.kinds)
        filters["kind"] = kind
    if stage:
        filters["stage"] = text(stage, 12)
    start = max(int(page) - 1, 0) * 30
    rows = frappe.get_all(
        a.DT,
        filters=filters,
        fields="name kind day until audience stage owner modified".split(),
        limit_start=start,
        limit_page_length=30,
        order_by="modified desc,name desc",
    )
    return dict(
        kinds=ctx.kinds,
        manager=ctx.manager,
        admin=ctx.admin,
        rows=[summary(ctx, r) for r in rows],
        total=frappe.db.count(a.DT, filters),
    )


def _record(company, canteen, key, lock=False):
    ctx = a.staff(company, canteen)
    doc = a.get(ctx, key, lock)
    c.permission(doc.kind in ctx.kinds)
    if (
        doc.kind in ("child", "committee")
        and not ctx.admin
        and c.allowed_values("Student Batch Name")
    ):
        c.permission(doc.subject in sources.choices(ctx, doc.kind))
    return ctx, doc


@frappe.whitelist(methods=["POST"])
def detail(company, canteen, key):
    ctx, doc = _record(company, canteen, key)
    d = json.loads(doc.payload)
    directory._event("查阅公示材料", key, doc.kind, company)
    return dict(
        **summary(ctx, doc),
        rows=d["rows"],
        form=d["form"],
        history=json.loads(doc.history),
        media=[dict(label=m["label"], ref=m["ref"]) for m in d["media"]],
    )


@frappe.whitelist(methods=["POST"])
def proof(company, canteen, key, index):
    _, doc = _record(company, canteen, key)
    return load_media(doc, index)


@frappe.whitelist(methods=["POST"])
def decide(company, canteen, key, version, action, note=""):
    directory._locked()
    ctx, doc = _record(company, canteen, key, True)
    c.require(str(doc.modified) == version, "公示记录已更新，请刷新")
    info = summary(ctx, doc)
    note = text(note, 240, action == "退回")
    if action == "撤回":
        c.permission(info["withdraw"])
        doc.stage = "已撤回"
    else:
        c.permission(
            info["review"] and action in ("审核发布", "退回"),
            "须由其他学校负责人独立复核",
        )
        if action == "审核发布":
            data = json.loads(doc.payload)
            start, end = _shape(
                ctx, doc.kind, str(doc.day), str(doc.until), data["form"]
            )
            c.require(
                stamp(data["rows"])
                == stamp(_preview(ctx, doc.kind, start, end, data["form"])),
                "来源数据已变更，请退回重新核对",
            )
            if doc.kind != "notice":
                conflict = frappe.db.exists(
                    a.DT,
                    dict(
                        ctx.filters,
                        kind=doc.kind,
                        subject=doc.subject or "",
                        audience=doc.audience,
                        stage="已发布",
                        day=("<=", end),
                        until=(">=", start),
                    ),
                )
                c.require(not conflict, "同一范围已有公示，请先撤回旧版或调整日期")
            doc.stage = "已发布"
        else:
            doc.stage = "已退回"
        doc.reviewer = frappe.session.user
    a.log(doc, action, note)
    doc.save(ignore_permissions=True)
    directory._event("家校公示" + action, key, doc.kind, company)
    return doc.stage


@frappe.whitelist(methods=["GET"])
def qr(company, canteen):
    import pyqrcode

    a.staff(company, canteen)
    url = frappe.utils.get_url("/family_center")
    return dict(link=url, matrix=pyqrcode.create(url, error="M").code)


@frappe.whitelist(methods=["GET"])
def logs(company, canteen):
    ctx = a.staff(company, canteen)
    c.permission(ctx.manager)
    actions = [
        "家校公示送审",
        "家校公示审核发布",
        "家校公示退回",
        "家校公示撤回",
        "查阅公示材料",
        "家校查阅影像",
        "家长查看监控",
        "家长查阅公示",
        "家长查看本人子女",
    ]
    targets = frappe.get_all(
        a.DT, filters=dict(ctx.filters, kind=board._inside(ctx.kinds)), pluck="name"
    )
    rows = frappe.get_all(
        directory.EVENT,
        filters=dict(
            company=company,
            target=["in", targets + [canteen]],
            event_type=["in", actions],
        ),
        fields=["operator", "event_type", "target", "summary", "creation"],
        order_by="creation desc",
        limit_page_length=100,
    )
    return [
        dict(
            at=str(r.creation)[:19],
            action=r.event_type,
            target=r.target,
            summary=r.summary,
            user="授权用户"
            if r.event_type.startswith("家长") or r.event_type == "家校查阅影像"
            else r.operator,
        )
        for r in rows
    ]
