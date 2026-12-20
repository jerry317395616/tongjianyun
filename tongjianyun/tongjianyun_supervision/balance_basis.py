"""Period evidence and version-checked, school-scoped meal balance alerts."""

import hashlib
import json
import re
from decimal import Decimal

import frappe
from frappe.utils import now_datetime

from tongjianyun.canteen_ops import common as c
from tongjianyun.tongjianyun_supervision import (
    balance_book as book,
)
from tongjianyun.tongjianyun_supervision import (
    directory,
)
from tongjianyun.tongjianyun_supervision import (
    regional_board as board,
)

BASIS = "Tongjianyun Meal Balance Basis"
RULE = "Tongjianyun Meal Balance Rule"


def validated(kind, value):
    text = str(value).strip()
    if kind == book.PEOPLE:
        c.require(
            re.fullmatch(r"[1-9][0-9]{0,6}", text),
            "请填写期间实际就餐学生去重人数（正整数）。",
        )
        return text
    c.require(
        kind == book.OPENING and re.fullmatch(r"-?[0-9]{1,13}(?:\.[0-9]{1,2})?", text),
        "请填写期初结余，最多两位小数。",
    )
    return format(Decimal(text), ".2f")


def rule_values(months, limit):
    c.require(
        str(months) in [str(i) for i in range(2, 13)],
        "连续赤字按 2 至 12 个完整自然月设置。",
    )
    text = str(limit).strip()
    if text:
        c.require(
            re.fullmatch(r"[0-9]{1,3}(?:\.[0-9]{1,2})?", text)
            and 0 < Decimal(text) <= 100,
            "结余率上限须大于 0 且不超过 100，留空停用。",
        )
    return int(months), text


def rules(schools):
    values = {k: dict(months=2, limit=None, version="", name="") for k in schools}
    if schools:
        for r in board._rows(
            RULE,
            dict(company=board._inside(schools)),
            "name company modified months rate_limit",
        ):
            values[r.company] = dict(
                months=int(r.months),
                limit=Decimal(r.rate_limit) if r.rate_limit else None,
                version=str(r.modified),
                name=r.name,
            )
    return values


def version(rules):
    values = sorted((co, r["version"]) for co, r in rules.items())
    return hashlib.sha256(json.dumps(values, ensure_ascii=False).encode()).hexdigest()


def save_rule(schools, token, months, limit):
    c.permission(
        schools and all(s["rule"] for s in schools.values()),
        "仅可对获授权学校统一设置预警。",
    )
    months, text = rule_values(months, limit)
    existing = rules(schools)
    c.require(token == version(existing), "学校范围或规则已更新，请刷新后再保存。")
    for co, r in existing.items():
        doc = frappe.get_doc(RULE, r["name"]) if r["name"] else frappe.new_doc(RULE)
        doc.company = co
        doc.months = months
        doc.rate_limit = text
        doc.save(ignore_permissions=True)
        directory._event(
            "经费预警规则",
            doc.name,
            f"连续赤字 {months} 个月，结余率上限 " + (text + "%" if text else "停用"),
            co,
        )
    return len(schools)


def evidence(school, q):
    return board._rows(
        BASIS,
        dict(
            company=school["id"],
            currency=school["currency"],
            start_date=("<=", q.start),
        ),
        "name company currency start_date end_date basis_type value_text state owner reviewed_at reviewer evidence modified",
    )


def relevant(row, q):
    return str(row.start_date) == str(q.start) and (
        row.basis_type == book.OPENING or str(row.end_date) == str(q.end)
    )


def public_records(rows, q):
    relevant_rows = sorted(
        (r for r in rows if relevant(r, q)), key=lambda r: str(r.modified), reverse=True
    )
    return [
        dict(
            name=r.name,
            kind=r.basis_type,
            value=r.value_text,
            state=r.state,
            reference=r.evidence,
            time=str(r.modified)[:19],
            version=str(r.modified),
            own=r.owner == frappe.session.user,
            review=r.state == book.PENDING and r.owner != frappe.session.user,
        )
        for r in relevant_rows
    ]


def propose(school, q, kind, value, reference):
    c.permission(school["basis"])
    amount = validated(kind, value)
    c.require(
        isinstance(reference, str)
        and 1 <= len(reference.strip()) <= 100
        and not any(ch in reference for ch in "\r\n\t<>"),
        "请填写有效的核对依据编号，不含人员信息。",
    )
    records = evidence(school, q)
    c.require(
        not any(
            relevant(r, q) and r.basis_type == kind and r.state == book.PENDING
            for r in records
        ),
        "已有同一期间的待复核依据。",
    )
    doc = frappe.get_doc(
        dict(
            doctype=BASIS,
            company=school["id"],
            currency=school["currency"],
            start_date=q.start,
            end_date=q.start if kind == book.OPENING else q.end,
            basis_type=kind,
            value_text=amount,
            evidence=reference.strip(),
            state=book.PENDING,
        )
    )
    doc.insert(ignore_permissions=True)
    directory._event(
        "登记经费依据", doc.name, f"{q.start} · {kind} · 待复核", school["id"]
    )
    return doc.name


def review(school, q, name, token, decision):
    c.permission(school["basis"] and isinstance(name, str))
    c.require(decision in (book.VERIFIED, "已驳回"), "请选择复核结果。")
    row = next(
        (r for r in evidence(school, q) if relevant(r, q) and r.name == name), None
    )
    c.permission(
        row and row.owner != frappe.session.user, "仅可复核授权学校内他人登记的依据。"
    )
    doc = frappe.get_doc(BASIS, row.name)
    c.require(
        str(doc.modified) == token and doc.state == book.PENDING,
        "记录已经更新，请重新核对。",
    )
    doc.state = decision
    doc.reviewer = frappe.session.user
    doc.reviewed_at = now_datetime()
    doc.save(ignore_permissions=True)
    directory._event(
        "复核经费依据",
        doc.name,
        f"{q.start} · {doc.basis_type} · {decision}",
        school["id"],
    )
    return decision
