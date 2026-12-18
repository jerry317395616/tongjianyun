"""Re-evaluate the receipt's arrival-day rules without changing acceptance or stock."""

from collections import defaultdict
from datetime import timedelta
from hashlib import sha256
import json

from frappe.utils import getdate

from tongjianyun.canteen_ops import common as c
from tongjianyun.tongjianyun_supervision import regional_board as board

PHOTO = "验收现场照片"
TYPES = (
    "送货单",
    "产品合格证明",
    "同批次检验报告",
    "检疫证明",
    "肉品品质检验合格证",
    "食品经营资质",
    "其他票证",
    PHOTO,
)
RULE = "Tongjianyun Canteen Evidence Rule"


class Rules:
    def __init__(self, companies, sites):
        self.policies = defaultdict(list)
        self.rules = defaultdict(list)
        self.groups = {}
        if not companies or not sites:
            return
        policies = board._rows(
            c.POLICY,
            dict(company=board._inside(companies), canteen=board._inside(sites), docstatus=1),
            "name company canteen from_date to_date require_photo",
        )
        for p in policies:
            if p.company in companies and p.canteen in sites and sites[p.canteen][0].company == p.company:
                self.policies[p.company, p.canteen].append(p)
        if policies:
            for r in board._rows(
                RULE,
                dict(
                    parenttype=c.POLICY,
                    parentfield="evidence_rules",
                    parent=board._inside({p.name for p in policies}),
                ),
                "parent item_group evidence_type require_matching_batch require_expiry",
            ):
                self.rules[r.parent].append(r)
        if any(r.item_group for rows in self.rules.values() for r in rows):
            self.groups = {g.name: (g.lft, g.rgt) for g in board._rows("Item Group", {}, "name lft rgt")}

    def policy(self, company, site, day):
        if not day:
            return None
        found = [
            p
            for p in self.policies[company, site]
            if p.from_date and p.to_date and getdate(p.from_date) <= day <= getdate(p.to_date)
        ]
        return found[0] if len(found) == 1 else None

    def applicable(self, policy, group):
        # Parent and leaf requirements for the same certificate are both mandatory.
        result = {}
        if not policy:
            return result
        for rule in self.rules[policy.name]:
            if rule.item_group and rule.item_group != group:
                outer = self.groups.get(rule.item_group)
                inner = self.groups.get(group)
                if not (outer and inner and outer[0] <= inner[0] and outer[1] >= inner[1]):
                    continue
            need = result.setdefault(rule.evidence_type, dict(lot=False, expiry=False))
            need["lot"] |= bool(rule.require_matching_batch)
            need["expiry"] |= bool(rule.require_expiry)
        return result


def _entry(doc, ev, kind, token, today, file=None):
    f = file or {}
    until = getdate(f["until"]) if f.get("until") else None
    key = sha256(json.dumps([doc.name, ev.get("name"), kind, token], ensure_ascii=False).encode()).hexdigest()
    issues = []
    photo = kind == PHOTO
    if file:
        if not file.get("file"):
            issues.append("原件缺失")
        if not photo and not file.get("number"):
            issues.append("缺少编号")
    return dict(
        id=key,
        kind=kind,
        source=ev.get("name") if photo else ev.get("delivery"),
        number=f.get("number"),
        code=f.get("code"),
        lot=f.get("lot"),
        until=str(until or ""),
        added=f.get("added_at"),
        expiry="已过期"
        if until and until < today
        else "即将到期"
        if until and until <= today + timedelta(days=30)
        else "有效"
        if until
        else "未注明",
        issues=issues,
        required=0,
        met=0,
        missing=False,
        photo=photo,
        actual=bool(file),
        lines=[],
        basis=[],
        _file=f,
        _event=ev,
    )


def _conditions(row, line, need, day):
    problems = [issue for issue in row["issues"] if issue in ("原件缺失", "缺少编号")]
    whole = row["kind"] == "送货单" and not row["code"] and not row["lot"]
    if not whole and (
        (row["lot"] and row["lot"] != line["lot"])
        or (need["lot"] and (not line["lot"] or row["lot"] != line["lot"] or row["code"] != line["code"]))
    ):
        problems.append("批号不符")
    if not row["until"] and need["expiry"]:
        problems.append("缺少有效期")
    if row["until"] and getdate(row["until"]) < day:
        problems.append("到货时已过期")
    return problems


def _check(doc, ev, today, day, actual, kind, need, line, gaps):
    choices = [r for r in actual if r["kind"] == kind and (not r["code"] or r["code"] == line["code"])]
    note = ev.get("verified_note")
    if kind == "送货单" and note:
        choices = [r for r in choices if r["code"] or r["lot"] or r["_file"]["ticket"] == note]
    choices.sort(key=lambda r: (r["lot"] != line["lot"], not r["code"], r["id"]))
    checked = [(r, _conditions(r, line, need, day)) for r in choices]
    selected = next((r for r, issues in checked if not issues), None)
    if selected:
        selected["met"] += 1
    elif not checked:
        selected = _entry(doc, ev, kind, ["missing", line["code"], line["lot"], line["trace"]], today)
        selected.update(missing=True, issues=["缺少" + kind], lines=[line])
        gaps.append(selected)
    else:
        picked, issues = min(checked, key=lambda pair: len(pair[1]))
        if "批号不符" in issues and picked["lot"] and picked["lot"] != line["lot"]:
            # One certificate can be valid for its own lot and cannot cover another.
            selected = _entry(doc, ev, kind, ["mismatch", line["code"], line["lot"], line["trace"]], today)
            selected.update(issues=["无匹配批号的" + kind], missing=True, lines=[line])
            gaps.append(selected)
        else:
            selected = picked
            selected["issues"] = list(dict.fromkeys(selected["issues"] + issues))
    selected["required"] += 1
    selected["basis"].append(
        dict(
            code=line["code"], batch=line["lot"] or line["trace"], matching=need["lot"], expiry=need["expiry"]
        )
    )


def inspect(doc, ev, rules, groups, today):
    actual = []
    gaps = []
    day = getdate(ev["arrived"]) if ev.get("arrived") else None
    policy = rules.policy(doc.company, ev.get("site"), day)
    accepted = {}
    allowed = {(i.purchase_order_item, i.item_code) for i in doc.lines if i.purchase_order == ev.get("order")}
    for item in ev["lines"]:
        if c.decimal(item["accepted"]) <= 0 or (item["order_item"], item["code"]) not in allowed:
            continue
        k = (item["code"], item["lot"], item["trace"])
        if k not in accepted:
            accepted[k] = dict(
                code=k[0],
                lot=k[1],
                trace=k[2],
                made=item["made"],
                expires=item["expires"],
                title=item["code"],
                qty=0,
                unit=item["unit"],
            )
        accepted[k]["qty"] += item["accepted"]
    names = {
        i.item_code: i.item_name or i.item_code for i in doc.lines if i.purchase_order == ev.get("order")
    }
    lines = [dict(v, title=names[v["code"]]) for v in accepted.values() if v["code"] in names]
    for f in doc.files:
        if f["source"] != (ev["name"] if f.get("photo") else ev["delivery"]):
            continue
        r = _entry(doc, ev, f["kind"], f["ticket"], today, f)
        r["lines"] = [
            i
            for i in lines
            if (not r["code"] or r["code"] == i["code"]) and (not r["lot"] or r["lot"] == i["lot"])
        ]
        if r["lot"] and not r["lines"]:
            r["issues"].append("批号不符")
        if r["until"] and day and getdate(r["until"]) < day:
            r["issues"].append("到货时已过期")
        actual.append(r)
    if not lines:
        gap = _entry(doc, ev, "规则待核对", "unlinked", today)
        gap["issues"].append("入库食材与验收行无法核实")
        gaps.append(gap)
    for line in lines:
        required = rules.applicable(policy, groups.get(line["code"]))
        if not required:
            gap = _entry(doc, ev, "规则待核对", [line["code"], line["lot"], line["trace"]], today)
            gap["lines"] = [line]
            gap["issues"].append("无唯一有效的到货日规则" if not policy else "缺少适用票证规则")
            gaps.append(gap)
        for kind, need in required.items():
            _check(doc, ev, today, day, actual, kind, need, line, gaps)
    if policy and policy.require_photo and not any(r["photo"] for r in actual):
        gap = _entry(doc, ev, PHOTO, "missing-photo", today)
        gap.update(lines=lines, missing=True, issues=["缺少验收现场照片"])
        gaps.append(gap)
    for r in actual + gaps:
        if "原件缺失" in r["issues"]:
            r["missing"] = True
        r["policy"] = policy.name if policy else None
        r["state"] = (
            "待核对"
            if r["kind"] == "规则待核对"
            else "缺失"
            if r["missing"]
            else "异常"
            if r["issues"]
            else "已满足"
            if r["met"]
            else "已登记"
        )
        yield r
