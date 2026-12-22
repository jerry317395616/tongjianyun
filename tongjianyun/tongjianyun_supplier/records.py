"""Company-private profiles, traceable packaging and team assignments."""

import base64
import hashlib
import json

import frappe
from frappe.utils.file_manager import save_file

from tongjianyun import meal_supplier_portal as old
from tongjianyun.canteen_ops import common as c
from tongjianyun.ingredient_library import MARKER
from tongjianyun.tongjianyun_supervision import diet_files, directory

from . import access as a

FIELDS = {
    "company": ["企业简称", "联系人", "联系电话", "经营地址"],
    "product": ["商品名称", "品牌", "规格", "包装单位", "产地"],
    "driver": ["姓名", "联系电话", "健康证到期日"],
    "vehicle": ["车牌号", "车型", "运输温区"],
    "cert": ["证照名称", "证件编号", "到期日"],
}
PRIV = {
    "bill": "money",
    "change": "quote",
    "support": "orders",
    "pack": "orders",
    "product": "quote",
    "driver": "profile",
    "vehicle": "profile",
    "company": "profile",
    "cert": "profile",
}


def visible(ctx):
    return [k for k, v in PRIV.items() if v in ctx.rights]


def describe(row):
    data = a.body(row)
    proof = data.pop("_file", None)
    data.pop("_digest", None)
    return dict(
        id=row.name,
        kind=row.kind,
        co=row.company,
        site=row.canteen,
        vendor=row.supplier,
        title=row.title,
        stage=row.stage,
        ref=row.reference,
        day=str(row.business_day),
        version=str(row.modified),
        fields=data,
        proof=bool(proof),
        events=json.loads(row.history),
    )


def upload(row, encoded, ext):
    c.require(encoded and ext, "请上传文件")
    diet_files.original(encoded, ext)
    raw = diet_files.decode(encoded, 3 * 1024 * 1024)
    f = save_file(
        "supplier-" + frappe.generate_hash(length=18) + "." + ext,
        raw,
        a.DT,
        row.name,
        is_private=1,
    )
    c.permission(
        f.is_private
        and f.attached_to_name == row.name
        and f.attached_to_doctype == a.DT
    )
    return dict(_file=f.name, _digest=hashlib.sha256(raw).hexdigest())


def download(row):
    data = a.body(row)
    c.require(data.get("_file"), "未上传附件")
    f = frappe.get_doc("File", data["_file"])
    c.permission(
        f.is_private
        and f.attached_to_doctype == a.DT
        and f.attached_to_name == row.name
        and f.file_url.startswith("/private/files/")
    )
    raw = f.get_content()
    c.permission(hashlib.sha256(raw).hexdigest() == data["_digest"])
    if row.company:
        directory._event("供应商附件查阅", row.name, row.kind, row.company)
    return dict(
        content=base64.b64encode(raw).decode(), ext=f.file_name.rsplit(".", 1)[-1]
    )


def catalog():
    return {
        r.name: f"{r.item_name} · {r.stock_uom} · {r.name}"
        for r in frappe.get_all(
            "Item",
            filters={MARKER: 1, "disabled": 0, "is_stock_item": 1},
            fields=["name", "item_name", "stock_uom"],
            order_by="item_name",
        )
    }


def profile(ctx, d):
    kind = d["kind"]
    c.permission(kind in FIELDS and PRIV[kind] in ctx.rights)
    row = None
    if d.get("id"):
        row = a.record(ctx.vendor, d["id"], kind, True)
        a.version(row, d.get("version"))
        if d.get("disable"):
            c.require(kind != "company", "请保留企业资料")
            return a.revise(
                row, a.body(row), "已停用" if row.stage == "有效" else "有效"
            ).name
    raw = d.get("fields")
    c.require(isinstance(raw, dict), "请填写资料")
    data = {k: a.text(raw.get(k)) for k in FIELDS[kind]}
    for field, value in data.items():
        if field.endswith("到期日"):
            a.day(value)
    code = ""
    if kind == "product":
        code = a.text(d.get("code"))
        c.require(code in catalog(), "请选择标准食材")
        data["标准食材"] = code
        if row:
            c.require(code == row.reference, "请新建商品以更换标准食材")
    title = data[FIELDS[kind][0]]
    if not row:
        identity = a.key(ctx.vendor, kind) if kind == "company" else None
        if identity:
            c.require(
                not frappe.db.exists(a.DT, {"identity": identity}),
                "已有企业资料，请刷新",
            )
        row = a.new(ctx.vendor, kind, title, data, ref=code, unique=identity)
    else:
        row.title = title
        data.update({k: v for k, v in a.body(row).items() if k.startswith("_")})
    if d.get("file"):
        data.update(upload(row, d["file"], d["ext"]))
    c.require(kind != "cert" or data.get("_file"), "请上传证照原件")
    return a.revise(row, data, "有效", "更新企业资料").name


def accounts(vendor):
    names = frappe.get_all(
        "Portal User",
        filters=dict(parenttype="Supplier", parentfield="portal_users", parent=vendor),
        pluck="user",
    )
    if not names:
        return []
    return [
        dict(id=u.name, title=u.full_name or u.name, job=a.post(vendor, u.name))
        for u in frappe.get_all(
            "User",
            filters=dict(enabled=1, user_type="Website User", name=["in", names]),
            fields=["name", "full_name"],
        )
        if a.r.SUPPLIER in frappe.get_roles(u.name)
        and vendor in c.allowed_values("Supplier", u.name)
    ]


def assign(vendor, d, admin=False):
    if not admin:
        a.enforce(vendor, "team")
    user = a.text(d.get("user"))
    account = next((u for u in accounts(vendor) if u["id"] == user), None)
    c.permission(account and user != frappe.session.user)
    c.require(account["job"] == d.get("was"), "岗位已更新，请刷新")
    job = a.text(d.get("job"))
    c.require(job in a.JOBS, "请选择岗位")
    if not admin:
        c.permission(
            "供应商管理员" not in (job, account["job"]), "管理员变更由童健云管理员办理"
        )
    identity = a.key(vendor, "team", user)
    key = frappe.db.get_value(a.DT, dict(identity=identity), "name")
    if not key:
        return a.new(
            vendor, "team", user, {}, stage=job, unique=identity, ref=user
        ).name
    return a.revise(a.record(vendor, key, "team", True), {}, job).name


def pack(ctx, d):
    c.permission("pack" in ctx.rights)
    parts = d.get("parts")
    c.require(isinstance(parts, list) and 1 <= len(parts) <= 100, "请填写分装明细")
    lot = a.text(d.get("lot"))
    batch = a.text(d.get("package"))
    total = a.amount(d.get("qty"))
    identity = a.key(ctx.vendor, "pack", batch)
    c.require(not frappe.db.exists(a.DT, dict(identity=identity)), "原包编号已使用")
    labels = []
    allocated = c.ZERO
    used = defaultdict_qty(ctx)
    master = None
    for part in sorted(parts, key=lambda x: x["batch"]):
        doc, _ = old._batch(ctx.vendor, a.text(part["batch"]), write=True)
        a.scope(ctx, doc.company, doc.canteen, True)
        a.version(doc, part.get("version"))
        c.require(doc.progress in ("已接单", "备货", "分拣"), "请在接单后、发货前分装")
        l = next((x for x in doc.items if x.name == part.get("line")), None)
        c.require(
            l
            and (l.lot_number or l.receipt_trace_no) == lot
            and l.manufactured_on
            and l.expires_on,
            "请先登记并核对批号及日期",
        )
        profile = (l.item_code, l.uom, str(l.manufactured_on), str(l.expires_on))
        if master is None:
            master = profile
        c.require(
            profile == master and a.day(str(l.expires_on)) >= ctx.today,
            "同包食材、单位、生产日期和有效期须一致且未过期",
        )
        n = a.amount(part.get("qty"))
        allocated += n
        used[l.name] += n
        c.require(used[l.name] <= c.decimal(l.quantity), "分装量超过可分配数量")
        labels.append(
            dict(
                batch=doc.name,
                line=l.name,
                order=doc.purchase_order,
                co=doc.company,
                site=doc.canteen,
                qty=str(n),
                label=f"{batch}-{len(labels) + 1:03d}",
            )
        )
    c.require(allocated == total, "各标签数量合计须等于原包数量")
    return a.new(
        ctx.vendor,
        "pack",
        batch,
        dict(
            parts=labels,
            lot=lot,
            qty=str(total),
            code=master[0],
            unit=master[1],
            made=master[2],
            expires=master[3],
            fileNote=a.text(d.get("report", ""), 140, False),
        ),
        unique=identity,
    ).name


def defaultdict_qty(ctx):
    from collections import defaultdict

    totals = defaultdict(lambda: c.ZERO)
    for row in a.rows(ctx, ["pack"]):
        if row.stage == "有效":
            for item in a.body(row)["parts"]:
                totals[item["line"]] += c.decimal(item["qty"])
    return totals


def package_rows(ctx, records):
    for r in records:
        if r.kind == "pack":
            parts = a.body(r)["parts"]
            if not all(
                x["co"] in ctx.companies
                and x["site"] in ctx.sites
                and ctx.sites[x["site"]].company == x["co"]
                for x in parts
            ):
                continue
        yield describe(r)


def void_pack(ctx, d):
    c.permission("pack" in ctx.rights)
    row = a.record(ctx.vendor, d["id"], "pack", True)
    a.version(row, d.get("version"))
    c.require(row.stage == "有效", "标签已作废")
    data = a.body(row)
    for x in data["parts"]:
        a.scope(ctx, x["co"], x["site"])
        batch, _ = old._batch(ctx.vendor, x["batch"], write=True)
        c.require(batch.progress in ("已接单", "备货", "分拣"), "已发货分装不可作废")
    return a.revise(row, data, "已作废", a.text(d.get("reason"))).name


def check_packages(doc):
    if not doc.supplier or not frappe.db.table_exists(a.DT):
        return
    rows = {l.name: l for l in doc.items}
    from collections import defaultdict

    used = defaultdict(lambda: c.ZERO)
    for row in frappe.get_all(
        a.DT,
        filters=dict(kind="pack", supplier=doc.supplier, stage="有效"),
        pluck="payload",
    ):
        data = json.loads(row)
        for part in data["parts"]:
            if part["batch"] != doc.name:
                continue
            l = rows.get(part["line"])
            used[part["line"]] += c.decimal(part["qty"])
            c.require(
                doc.progress != "拒接"
                and l
                and l.item_code == data["code"]
                and l.uom == data["unit"]
                and str(l.manufactured_on) == data["made"]
                and str(l.expires_on) == data["expires"]
                and (l.lot_number or l.receipt_trace_no) == data["lot"]
                and used[l.name] <= c.decimal(l.quantity),
                "存在有效分装标签，请先作废后调整",
            )
