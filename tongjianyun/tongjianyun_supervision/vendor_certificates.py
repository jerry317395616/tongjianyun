"""Use the school's existing supplier credentials, never employee files or public URLs."""

import base64
from contextvars import ContextVar
from datetime import timedelta

import frappe
from frappe.utils import getdate
from frappe.utils.file_manager import save_file

from tongjianyun.canteen_ops import common as c
from tongjianyun.canteen_ops.common import permission, require
from tongjianyun.tongjianyun_supervision import directory, diet_files, vendor_scope as v, workforce

_TICKET = ContextVar("tjy_vendor_cert", default=None)
FIELDS = "name company canteen supplier subject_kind docstatus modified credential_type credential_number issuer from_date to_date evidence"
LIMIT = 3 * 1024 * 1024


def validate_registration(doc):
    """A request cannot set this context. It is bound to exactly one checked document."""
    ticket = _TICKET.get()
    if not ticket or ticket[0] is not doc:
        return False
    _, company, site, vendor = ticket
    permission(
        doc.doctype == c.CREDENTIAL
        and doc.subject_kind == "供应商"
        and not doc.employee
        and (doc.company, doc.canteen, doc.supplier) == (company, site, vendor)
        and doc.docstatus in (0, 1)
    )
    c.dates(doc.from_date, doc.to_date)
    c.attached_file(doc, doc.evidence)
    return True


def _files(rows):
    names = {r.name: r.evidence for r in rows if (r.evidence or "").startswith("/private/files/")}
    if not names:
        return {}
    candidates = v.board._rows(
        "File",
        dict(
            is_private=1,
            is_folder=0,
            attached_to_doctype=c.CREDENTIAL,
            attached_to_name=v.board._inside(names),
        ),
        "name file_url attached_to_name attached_to_field",
    )
    return {
        f.attached_to_name: f.name
        for f in candidates
        if names.get(f.attached_to_name) == f.file_url and f.attached_to_field in ("", None, "evidence")
    }


def state(row, day, proof):
    if not row.docstatus:
        return "草稿"
    if not row.from_date or not row.to_date:
        return "待核对"
    if getdate(row.to_date) < day:
        return "已过期"
    if getdate(row.from_date) > day:
        return "未生效"
    if not proof:
        return "待核对"
    return "即将到期" if getdate(row.to_date) <= day + timedelta(days=30) else "有效"


def _visible(reg, items, rows):
    return [
        r
        for r in rows
        if r.subject_kind == "供应商"
        and r.docstatus in (0, 1)
        and r.supplier in items
        and r.company in items[r.supplier].visible
        and reg.schools[r.company]["cert"]
        and reg.sites.get(r.canteen, {}).get("company") == r.company
    ]


def cards(reg, items, day):
    companies = {k for k, s in reg.schools.items() if s["cert"]}
    if not companies or not items:
        return []
    rows = _visible(
        reg,
        items,
        v.board._rows(
            c.CREDENTIAL,
            dict(
                subject_kind="供应商",
                supplier=v.board._inside(items),
                company=v.board._inside(companies),
                docstatus=("<", 2),
            ),
            FIELDS,
        ),
    )
    files = _files(rows)
    result = []
    for r in rows:
        s = reg.schools[r.company]
        proof = r.name in files
        permitted = s["proof"]
        result.append(
            dict(
                id=r.name,
                company=r.company,
                site=r.canteen,
                vendor=r.supplier,
                kind=r.credential_type,
                issuer=r.issuer,
                number=r.credential_number if permitted else workforce._mask(r.credential_number),
                start=str(r.from_date or ""),
                end=str(r.to_date or ""),
                state=state(r, day, proof),
                version=str(r.modified),
                original=bool(proof and permitted),
                editable=bool(s["register"] and not r.docstatus and not reg.sites[r.canteen]["disabled"]),
            )
        )
    return sorted(result, key=lambda r: r["end"])


def _existing(reg, obj, cert, update=False):
    permission(isinstance(cert, str) and 0 < len(cert) <= 140)
    filters = dict(name=cert, subject_kind="供应商", supplier=obj.doc.name, docstatus=("<", 2))
    rows = _visible(reg, {obj.doc.name: obj}, v.board._rows(c.CREDENTIAL, filters, FIELDS))
    permission(len(rows) == 1 and rows[0].name == cert)
    r = rows[0]
    v.authorized(reg, r.company, "register" if update else "proof")
    doc = frappe.get_doc(c.CREDENTIAL, cert, for_update=update)
    permission(
        not doc.employee
        and (doc.company, doc.canteen, doc.supplier, doc.subject_kind, doc.docstatus)
        == (r.company, r.canteen, r.supplier, "供应商", r.docstatus)
    )
    return doc


@frappe.whitelist(methods=["POST"])
def original(vendor, cert):
    reg = v.scope()
    doc = _existing(reg, v.partner(reg, vendor), cert)
    file_id = _files([doc]).get(cert)
    permission(file_id)
    attachment = frappe.get_doc("File", file_id)
    permission(
        attachment.is_private
        and not attachment.is_folder
        and attachment.attached_to_doctype == c.CREDENTIAL
        and attachment.attached_to_name == doc.name
        and attachment.attached_to_field in ("", None, "evidence")
        and attachment.file_url == doc.evidence
        and doc.evidence.startswith("/private/files/")
    )
    require((attachment.file_size or 0) <= workforce.MAX_BYTES, "原件超过 12 MB。")
    raw = attachment.get_content()
    require(isinstance(raw, bytes) and len(raw) <= workforce.MAX_BYTES, "文件格式或大小不符。")
    mime = workforce._mime(raw)
    directory._event("供应商·查看证照原件", vendor, cert, doc.company)
    return dict(mime=mime, content=base64.b64encode(raw).decode("ascii"))


@frappe.whitelist(methods=["POST"])
def register(vendor, data, cert="", version="", attachment="", kind="", action="draft"):
    directory._locked()
    reg = v.scope()
    data = directory._object(data)
    require(
        action in ("draft", "submit")
        and set(data) <= {"company", "site", "kind", "number", "issuer", "start", "end"},
        "请核对登记内容。",
    )
    co, site = data.get("company"), data.get("site")
    v.authorized(reg, co, "register")
    obj = v.partner(reg, vendor)
    permission(
        co in obj.visible
        and isinstance(site, str)
        and reg.sites.get(site, {}).get("company") == co
        and not reg.sites[site]["disabled"]
    )
    c.lock_company(co)
    if cert:
        doc = _existing(reg, obj, cert, update=True)
        permission(doc.company == co and doc.canteen == site)
        require(doc.docstatus == 0 and str(doc.modified) == version, "仅能修改当前版本的草稿，请刷新。")
    else:
        doc = frappe.new_doc(c.CREDENTIAL)
        doc.update(dict(subject_kind="供应商", supplier=vendor, company=co, canteen=site))
    first, last = v.period(data.get("start"), data.get("end"), True)
    doc.update(
        dict(
            credential_type=v.text(data.get("kind"), 120, True),
            credential_number=v.text(data.get("number"), 120, True),
            issuer=v.text(data.get("issuer"), 120, True),
            from_date=first,
            to_date=last,
        )
    )
    if attachment or kind:
        diet_files.original(attachment, kind)
    require(action != "submit" or attachment or doc.evidence, "请上传证照原件后提交。")
    ticket = _TICKET.set((doc, co, site, vendor))
    try:
        doc.save(ignore_permissions=True)
        if attachment:
            raw = diet_files.decode(attachment, LIMIT)
            attached = save_file(
                "vendor-" + frappe.generate_hash(length=18) + "." + kind,
                raw,
                c.CREDENTIAL,
                doc.name,
                is_private=1,
                df="evidence",
            )
            doc.evidence = attached.file_url
            require(doc.name in _files([doc]), "未能绑定私有证照原件。")
            doc.save(ignore_permissions=True)
        if action == "submit":
            require(doc.name in _files([doc]), "原件与当前证照不符。")
            doc.submit()
    finally:
        _TICKET.reset(ticket)
    directory._event("供应商·提交证照" if action == "submit" else "供应商·保存证照草稿", vendor, doc.name, co)
    return doc.name
