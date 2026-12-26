"""Explicit, two-pass DingTalk school imports. The browser cannot supply external records."""

import json
from collections import Counter, defaultdict

import frappe
from frappe.utils import now, today

from tongjianyun import education_meal_classes as batches
from tongjianyun.canteen_ops.common import lock_company, permission, require
from tongjianyun.education_meal_students import ROSTER_ONLY, roster_import
from tongjianyun.tongjianyun_supervision import menu_access

from . import directory as dd
from .class_matching import assignments, class_rows, digest, label, normalized, standard_name, suggestions
from .dingtalk import DirectoryError
from .education import SchoolClient

MODES = {"classes": "班级关联", "students": "学生名册", "families": "家长关联"}
STALE = "预览后资料已变化，请重新预览。"
BATCH = batches.DOCTYPE


def _guard(company, mode):
    dd._guard(company)
    require(isinstance(mode, str) and mode in MODES, "请选择家校同步范围。")
    permission(_can_read(company, mode))


def _can_read(company, mode):
    """Check the additional school records gate after directory admin authorization."""
    blocked = menu_access.restrictions()[0]
    for dt in [BATCH] if mode == "classes" else [BATCH, "Student"]:
        if company in blocked.get("DocType:" + dt, ()) or not frappe.has_permission(dt, "read"):
            return False
    return mode in MODES and (
        mode != "families" or all(
            company not in blocked.get("DocType:" + dt, ()) for dt in ("Guardian", "Student Guardian")
        )
    )


def _years(company):
    query = dict(docstatus=["<", 2], year_end_date=[">=", today()])
    data = {}
    for owner in (company, ["is", "not set"]):
        for r in frappe.get_all(
            "Academic Year",
            filters=dict(query, company=owner),
            fields=["name", "year_start_date", "year_end_date"],
            order_by="year_start_date",
        ):
            if r.year_start_date and r.year_start_date <= r.year_end_date:
                data.setdefault(
                    str(r.year_start_date),
                    dict(name=r.name, start=str(r.year_start_date), end=str(r.year_end_date)),
                )
    return dict(sorted(data.items()))


def _config(row, lock=False):
    value = frappe.db.get_value(dd.LINK, row.name, "school_links", for_update=lock)
    return json.loads(value or "{}")


def class_suggestions(row, snap, active, *, with_advisers=False):
    values = _config(row)
    current = {
        (start, key): item
        for start, group in values.get("years", {}).items()
        if start <= today() <= group["end"]
        for key, item in group["links"].items()
    }
    people = snap.get("people", {})
    hints = suggestions(current, people, active)
    if not with_advisers:
        return hints
    advisers = defaultdict(set)
    for entry in current.values():
        if entry["target"] in active:
            for uid, teacher in assignments(entry["teachers"], people).items():
                if teacher.get("adviser") is True:
                    advisers[uid].add(entry["target"])
    return hints, {uid: sorted(classes) for uid, classes in advisers.items()}


def _context(company, revision, mode, year="", group="", lock=False):
    _guard(company, mode)
    require(all(isinstance(v, str) for v in (revision, year, group)), "请核对园所和学年。")
    if lock:
        lock_company(company)
        row = dd._locked(company, revision, full=True)
    else:
        row = dd._row(company, full=True)
        require(row and row.app_key, "请先接入钉钉。")
        dd._check_revision(row, revision)
    require(row.root_id == "1", "内部子部门不能代表整个校区。请先核对全园应用的授权范围。")
    years = _years(company)
    if not year:
        year = next((y for y in years if y <= today()), "")
    require(year in years, "请先在学校管理中维护本园当前学年。")
    period = years[year]
    require(mode == "classes" or year <= today(), "新学年开始后再转入学生，避免提前改变当前供餐名单。")
    cfg = _config(row, lock)
    links = cfg.setdefault("years", {}).setdefault(year, dict(end=period["end"], links={}))
    links["end"] = period["end"]
    local, meal_classes = {}, set()
    for b in frappe.qb.get_query(
        BATCH,
        filters=dict(company=company),
        fields=["name", "batch_name", "disabled", "start_date", "end_date", "modified", batches.MEAL_ONLY],
        order_by="name",
        for_update=lock,
    ).run(as_dict=True):
        if (
            not b.disabled
            and (not b.start_date or str(b.start_date) <= max(year, today()))
            and (not b.end_date or str(b.end_date) >= max(year, today()))
        ):
            local[b.name] = str(b.modified)
            if b.get(batches.MEAL_ONLY) and b.batch_name == b.name:
                meal_classes.add(b.name)
    scope = group.split(",") if group else []
    chosen = links["links"].get(group) or {}
    if mode != "classes":
        require(
            scope
            and len(scope) == len(set(scope))
            and all(links["links"].get(k, {}).get("target") in local for k in scope),
            "请先关联当前学年的有效班级。",
        )
    else:
        require(not group, "请重新加载班级列表。")
    return frappe._dict(
        company=company,
        row=row,
        year=year,
        years=years,
        group=group,
        mode=mode,
        period=period,
        config=cfg,
        local=local,
        links=links["links"],
        chosen=chosen,
        scope=scope,
        meal_classes=meal_classes,
        people=json.loads(row.snapshot or "{}").get("people", {}),
        lock=lock,
    )


def _progress(ctx):
    active = {v["target"] for v in ctx.links.values() if v["target"] in ctx.local}
    students = families = 0
    blocked = menu_access.restrictions()[0]
    if (
        active
        and ctx.company not in blocked.get("DocType:Student", ())
        and frappe.has_permission("Student", "read")
    ):
        enrolled = set(ctx.config.get("students", {}).values())
        if enrolled:
            enrolled = set(
                frappe.get_all(
                    "Student",
                    filters={
                        "name": ["in", list(enrolled)],
                        "enabled": 1,
                        "custom_student_batch": ["in", list(active)],
                    },
                    pluck="name",
                    limit_page_length=0,
                )
            )
        students = len(enrolled)
        parents = set(ctx.config.get("guardians", {}).values())
        if parents and enrolled and _can_read(ctx.company, "families"):
            families = frappe.db.count(
                "Student Guardian",
                dict(
                    parenttype="Student",
                    parentfield="guardians",
                    parent=["in", list(enrolled)],
                    guardian=["in", list(parents)],
                ),
            )
    staff = suggestions(ctx.links, ctx.people, active)
    bindings = json.loads(ctx.row.bindings or "{}")
    employees = [
        bindings[k]["employee"]
        for k in staff
        if k in bindings and bindings[k]["name"] == ctx.people[k]["name"]
    ]
    enabled = 0
    if employees and ctx.company not in blocked.get("DocType:Employee", ()):
        enabled = frappe.db.sql(
            """SELECT COUNT(DISTINCT e.user_id) FROM tabEmployee e
            JOIN tabUser u ON e.user_id=u.name AND u.enabled=1
            WHERE e.company=%s AND e.status='Active' AND e.name IN %s""",
            (ctx.company, tuple(employees)),
        )[0][0]
    return dict(students=students, families=families, teachers=len(staff), enabled=enabled)


def _summary(ctx):
    return dict(
        year=ctx.year,
        years=ctx.years,
        local=list(ctx.local),
        progress=_progress(ctx),
        revision=ctx.row.revision,
        groups=[
            dict(
                key=k,
                name=v["name"],
                target=v["target"],
                path=v["path"],
                count=len(v["teachers"]),
                active=v["target"] in ctx.local,
            )
            for k, v in ctx.links.items()
        ],
    )


@frappe.whitelist(methods=["POST"])
def overview(company, revision, year=""):
    ctx = _context(company, revision, "classes", year)
    cached = frappe.cache.get_value(_cache_key(ctx))
    if cached:
        return dict(_plan(ctx, cached["source"])[0], checked=cached["checked"], cached=True)
    return _summary(ctx)


def _cache_key(ctx):
    return "tjy-class-preview:" + digest(
        [frappe.session.user, ctx.company, ctx.row.name, ctx.row.revision, ctx.year]
    )


def _remember(ctx, source):
    checked = now()
    # Never cache student or guardian lists. A cached view cannot authorize a write.
    if ctx.mode == "classes":
        frappe.cache.set_value(_cache_key(ctx), dict(source=source, checked=checked), expires_in_sec=300)
    return checked


def _fetch(ctx):
    row = ctx.row
    client = SchoolClient(row.app_key, dd._credentials(row), row.root_id)
    client.check_school(row.root_title)
    groups = client.classes()
    if ctx.mode == "classes":
        for key, entry in groups.items():
            entry["staff"] = client.members(key, "teacher")
        return dict(classes=groups)
    sources = {}
    for key in ctx.scope:
        entry = groups.get(key)
        require(
            entry and all(entry[k] == ctx.links[key][k] for k in ("name", "grade", "path")),
            "源班级已变化或不可见，请先复核班级关联。",
        )
        part = dict(students=client.members(key, "student"))
        if ctx.mode == "families":
            part["relations"] = [
                dict(parent=p, child=s, **data) for (p, s), data in client.families(key).items()
            ]
        sources[key] = part
    return sources[ctx.group] if len(ctx.scope) == 1 else dict(groups=sources)


def _propose_names(ctx, rows):
    # Education uses a globally unique batch name. Show the actual target, including any school suffix.
    desired = {}
    for r in rows:
        if r.get("missing"):
            continue
        standard = standard_name(r["name"], r["grade"])
        if r["status"] == "待新增":
            desired[r["key"]] = {"standard": standard, "original": r["name"]}
        elif r["status"] == "已关联" and r["old"] in (ctx.get("meal_classes") or set()):
            original = label(r["old"], ctx.company)
            if standard != original and normalized(original) == normalized(standard):
                desired[r["key"]] = {"rename": standard}
    if not desired:
        return
    names = {
        name
        for choices in desired.values()
        for base in choices.values()
        for name in batches._batch_names(ctx.company, base)
    }
    existing = frappe.get_all(
        BATCH,
        or_filters={"name": ["in", list(names)], "batch_name": ["in", list(names)]},
        fields=["name", "batch_name"],
        limit_page_length=0,
    )
    occupied = {n for b in existing for n in (b.name, b.batch_name)}
    for r in rows:
        for field, base in desired.get(r["key"], {}).items():
            proposed = next((n for n in batches._batch_names(ctx.company, base) if n not in occupied), None)
            if proposed and len(proposed) <= 140:
                r[field] = proposed
        if r["status"] == "待新增" and not r.get("standard"):
            r["status"] = "待核对"


def _rename(ctx, old, new):
    # Only rename a confirmed, locally owned meal class. No merge, no free-form target from the browser.
    require(old in ctx.meal_classes and new not in ctx.local, STALE)
    permission(frappe.has_permission(BATCH, "write", doc=old))
    require(not frappe.db.exists(BATCH, new) and not frappe.db.exists(BATCH, {"batch_name": new}), STALE)
    from frappe.model.rename_doc import rename_doc

    result = rename_doc(BATCH, old, new, force=True, merge=False, show_alert=False, rebuild_search=False)
    require(result == new, STALE)
    if frappe.db.get_value(BATCH, new, "batch_name") != new:
        frappe.db.set_value(BATCH, new, "batch_name", new)
    for period in ctx.config["years"].values():
        for link in period["links"].values():
            if link["target"] == old:
                link["target"] = new
    ctx.local[new] = ctx.local.pop(old)


def _save_classes(ctx, source, picks, rows=None):
    occupied = {v["target"] for v in ctx.links.values()}
    created = detached = renamed = 0
    planned = {r["key"]: r for r in rows or []}
    if any(v in ("new", "original", "rename") for v in picks.values()):
        frappe.db.get_value("DocType", BATCH, "name", for_update=True)
    for key, choice in picks.items():
        old = ctx.links.get(key)
        if choice == "detach":
            require(old, STALE)
            del ctx.links[key]
            detached += 1
            continue
        item = source["classes"].get(key)
        require(item, STALE)
        proposal = planned.get(key, {})
        if choice == "rename":
            require(old and proposal.get("rename"), STALE)
            _rename(ctx, old["target"], proposal["rename"])
            renamed += 1
            continue
        if choice in ("new", "original"):
            permission(frappe.has_permission(BATCH, "create"))
            require(not old and proposal.get("status") == "待新增", STALE)
            name = proposal.get("standard" if choice == "new" else "original")
            require(
                name
                and name not in ctx.local
                and not frappe.db.exists(BATCH, name)
                and not frappe.db.exists(BATCH, {"batch_name": name}),
                STALE,
            )
            target = batches._new_meal_class(ctx.company, name, ctx.year, ctx.period["end"]).insert().name
            require(target == name, STALE)
            ctx.local[target] = ""
            created += 1
        else:
            require(choice.startswith("link:") and choice[5:] in ctx.local, "请选择本园有效班级。")
            target = choice[5:]
        require(not old or old["target"] == target, "更换班级前请单独确认解除原关联。")
        require(old or target not in occupied, "本学年一个本地班级只能关联一个钉钉班级。")
        occupied.add(target)
        ctx.links[key] = dict(
            name=item["name"],
            grade=item["grade"],
            path=item["path"],
            target=target,
            teachers=assignments(item["staff"], ctx.people),
        )
    linked = len(picks) - detached - created - renamed
    return (
        "，".join(
            f"{text} {n} 个"
            for text, n in (
                ("关联或更新", linked),
                ("新增", created),
                ("统一名称", renamed),
                ("解除关联", detached),
            )
            if n
        )
        + "。教师账号和权限未变更。"
    )


def _roster(ctx):
    rows = frappe.db.sql(
        """
        SELECT s.name,s.student_name,s.enabled,s.custom_student_batch AS batch,s.modified,
               s.custom_tjy_meal_roster_only AS meal_only
        FROM `tabStudent` s JOIN `tabStudent Batch Name` b ON b.name=s.custom_student_batch
        WHERE b.company=%s ORDER BY s.name"""
        + (" FOR UPDATE" if ctx.lock else ""),
        (ctx.company,),
        as_dict=True,
    )
    return {s.name: s for s in rows}


def _students(ctx, source, local=None):
    local = _roster(ctx) if local is None else local
    bindings = ctx.config.setdefault("students", {})
    used = set(bindings.values())
    same_name = defaultdict(list)
    for r in local.values():
        same_name[r.student_name].append(r)
    target = ctx.chosen["target"]
    rows = []
    names = Counter(s["name"] for s in source["students"].values())
    for uid, student in source["students"].items():
        name = student["name"]
        current = local.get(bindings.get(uid))
        choices = {}
        if uid in bindings:
            if not current or current.student_name != name or not current.enabled:
                status = "关联异常"
            elif current.batch == target:
                status = "已关联"
            elif current.meal_only:
                status = "待转班"
                choices["move"] = f"{current.batch} → {target}"
            else:
                status = "请在学籍中转班"
        elif names[name] > 1:
            status = "钉钉同名待核对"
        elif same_name[name]:
            status = "同名待核对"
            choices = {
                "link:" + r.name: f"{r.name} · {r.batch}"
                for r in same_name[name]
                if r.enabled and r.batch == target and r.name not in used
            }
            if not choices:
                status = "同名或跨班待核对"
        else:
            status = "待新增"
            choices["new"] = "新建供餐档案"
        rows.append(dict(key=digest(uid), name=name, status=status, choices=choices))
    for uid, key in bindings.items():
        s = local.get(key)
        if s and s.batch == target and s.enabled and uid not in source["students"]:
            rows.append(
                dict(
                    key=digest(uid),
                    name=s.student_name,
                    status="源班未返回",
                    choices={"graduate": "确认毕业，停用名册"} if s.meal_only else {},
                )
            )
    return rows, local


def _student_doc(key, local):
    doc = frappe.get_doc("Student", key, for_update=True)
    permission(key in local and doc.enabled and doc.get(ROSTER_ONLY) and doc.has_permission("write"))
    require(
        doc.custom_student_batch == local[key].batch and str(doc.modified) == str(local[key].modified), STALE
    )
    return doc


def _save_students(ctx, source, picks, local):
    links = ctx.config["students"]
    target = ctx.chosen["target"]
    ids = {digest(uid): uid for uid in set(links) | set(source["students"])}
    counts = Counter()
    for key, action in picks.items():
        uid = ids[key]
        if action == "new":
            permission(frappe.has_permission("Student", "create"))
            doc = frappe.new_doc("Student")
            doc.update(
                dict(first_name=source["students"][uid]["name"], custom_student_batch=target, enabled=1)
            )
            doc.insert()
            links[uid] = doc.name
            counts["新增"] += 1
        elif action.startswith("link:"):
            require(action[5:] not in links.values(), "同一档案不能重复关联。")
            permission(frappe.has_permission("Student", "write", doc=action[5:]))
            links[uid] = action[5:]
            counts["关联"] += 1
        else:
            doc = _student_doc(links[uid], local)
            if action == "move":
                doc.custom_student_batch = target
                counts["转班"] += 1
            else:
                doc.enabled = 0
                counts["毕业"] += 1
            doc.save()
    return "，".join(f"{k} {v} 人" for k, v in counts.items()) + "。"


def _families(ctx, source, local=None):
    local = _roster(ctx) if local is None else local
    links = ctx.config.setdefault("guardians", {})
    students = ctx.config.get("students", {})
    rows = []
    # Only resolve guardians already linked to this school's students.
    known = defaultdict(dict)
    if local:
        for r in frappe.db.sql(
            """
            SELECT sg.parent, g.name, g.guardian_name, g.user FROM `tabStudent Guardian` sg
            JOIN `tabGuardian` g ON g.name=sg.guardian
            WHERE sg.parenttype='Student' AND sg.parentfield='guardians' AND sg.parent IN %s
            ORDER BY sg.parent,g.name"""
            + (" FOR UPDATE" if ctx.lock else ""),
            (tuple(local),),
            as_dict=True,
        ):
            known[r.parent][r.name] = (r.guardian_name, bool(r.user))
    guardians = {k: v for records in known.values() for k, v in records.items()}
    for rel in source["relations"]:
        parent, child = rel["parent"], rel["child"]
        current = local.get(students.get(child))
        child_name = source["students"].get(child, {}).get("name")
        guardian = links.get(parent)
        choices = {}
        if (
            not current
            or not current.enabled
            or current.batch != ctx.chosen["target"]
            or current.student_name != child_name
        ):
            status = "先关联学生"
        elif guardian and guardian in known[current.name]:
            status = "已关联" if guardians[guardian][0] == rel["name"] else "家长姓名变化"
        elif not current.meal_only:
            status = "请在学籍中办理"
        elif guardian and guardians.get(guardian) != (rel["name"], False):
            status = "已有账号或档案变更，请单独核对"
        elif any(n == rel["name"] for n, _ in known[current.name].values()):
            status = "已有同名家长，请核对"
        else:
            status = "待确认"
            choices["family"] = "关联本园家长档案" if guardian else "创建家长档案并关联"
        rows.append(
            dict(
                key=digest([parent, child]),
                name=rel["name"],
                student=child_name or "未匹配",
                relation=rel["relation"],
                status=status,
                choices=choices,
            )
        )
    return rows, local


def _save_families(ctx, source, picks, local):
    guardians = ctx.config["guardians"]
    docs = {}
    for r in source["relations"]:
        parent, child = r["parent"], r["child"]
        if digest([parent, child]) not in picks:
            continue
        key = ctx.config["students"][child]
        if key not in docs:
            docs[key] = _student_doc(key, local)
        if parent not in guardians:
            # A school admin can add only a name-only guardian from a verified relation.
            guardian = frappe.get_doc(dict(doctype="Guardian", guardian_name=r["name"]))
            guardian.insert(ignore_permissions=True)
            guardians[parent] = guardian.name
        else:
            g = frappe.db.get_value("Guardian", guardians[parent], ["guardian_name", "user"], for_update=True)
            require(g and g[0] == r["name"] and not g[1], "请单独核实已有账号的监护权限。")
        relation = {"爸爸": "Father", "父亲": "Father", "妈妈": "Mother", "母亲": "Mother"}.get(
            r["relation"], "Others"
        )
        docs[key].append(
            "guardians", dict(guardian=guardians[parent], guardian_name=r["name"], relation=relation)
        )
    for doc in docs.values():
        doc.save()
    return f"确认 {len(picks)} 条家长关系，未创建登录账号或发送邀请。"


def _part(ctx, key):
    return frappe._dict({**ctx, "chosen": ctx.links[key], "group": key})


def _multi_rows(ctx, sources):
    local = _roster(ctx)
    rows = []
    appearances = Counter(digest(uid) for part in sources.values() for uid in part["students"])
    names = Counter(person["name"] for part in sources.values() for person in part["students"].values())
    for key, part in sources.items():
        items, _ = (_students if ctx.mode == "students" else _families)(_part(ctx, key), part, local)
        for r in items:
            if ctx.mode == "students":
                if r["status"] == "源班未返回" and appearances[r["key"]]:
                    continue  # A move is handled only at the destination, never as a simultaneous graduation.
                if appearances[r["key"]] > 1 or (r["status"] == "待新增" and names[r["name"]] > 1):
                    r.update(status="跨班重复待核对", choices={})
            r.update(key=key + ":" + r["key"], batch=ctx.links[key]["target"])
            rows.append(r)
    return rows, local


def _save_people(ctx, source, picks, local):
    save = _save_students if ctx.mode == "students" else _save_families
    if "groups" not in source:
        return save(ctx, source, picks, local)
    grouped = defaultdict(dict)
    for key, action in picks.items():
        group, uid = key.split(":", 1)
        grouped[group][uid] = action
    for group, changes in grouped.items():
        save(_part(ctx, group), source["groups"][group], changes, local)
    return f"已处理 {len(grouped)} 个班级，共 {len(picks)} 项。"


def _plan(ctx, source):
    if ctx.mode == "classes":
        rows = class_rows(ctx.company, source["classes"], ctx.links, ctx.local, ctx.people)
        _propose_names(ctx, rows)
        local = {}
    elif "groups" in source:
        rows, local = _multi_rows(ctx, source["groups"])
    else:
        rows, local = (_students if ctx.mode == "students" else _families)(ctx, source)
    stamp = digest(
        [ctx.company, ctx.row.revision, ctx.period, ctx.group, ctx.mode, source, ctx.local, local, rows]
    )
    return dict(rows=rows, stamp=stamp, **_summary(ctx)), local


def _source(ctx):
    try:
        return _fetch(ctx)
    except DirectoryError as exc:
        frappe.throw(f"{exc} 请检查钉钉教育家校通讯录读权限。未写入本次变更。")


@frappe.whitelist(methods=["POST"])
def preview(company, revision, year, mode, group=""):
    ctx = _context(company, revision, mode, year, group)
    source = _source(ctx)
    dd._check_revision(dd._row(company), revision)
    return dict(_plan(ctx, source)[0], checked=_remember(ctx, source))


def _picks(rows, mode, selections):
    entries = frappe.parse_json(selections)
    require(isinstance(entries, dict) and 0 < len(entries) <= 200, "每次请确认 1 至 200 条记录。")
    allowed = {r["key"]: r.get("choices", {}) for r in rows}
    for key, choice in entries.items():
        require(
            isinstance(choice, str) and key in allowed and (mode == "classes" or choice in allowed[key]),
            STALE,
        )
    return entries


@frappe.whitelist(methods=["POST"])
def apply(company, revision, year, mode, stamp, selections, confirm, group=""):
    require(company == confirm, "请核对接收学校。")
    before = _context(company, revision, mode, year, group)
    source = _source(before)
    # Only acquire locks after network I/O. Rebuild and validate every choice before any mutation.
    ctx = _context(company, revision, mode, year, group, lock=True)
    plan, local = _plan(ctx, source)
    require(plan["stamp"] == stamp, STALE)
    picks = _picks(plan["rows"], mode, selections)
    if mode == "classes":
        permission(frappe.has_permission(BATCH, "write"))
        result = _save_classes(ctx, source, picks, plan["rows"])
    else:
        permission(frappe.has_permission("Student", "write"))
        with roster_import(company):
            result = _save_people(ctx, source, picks, local)
    dd._write(ctx.row, school_links=dd._json(ctx.config))
    dd._audit(company, MODES[mode], "成功", f"{ctx.period['name']} · {ctx.chosen.get('target', '')} {result}")
    # Reuse the source just verified for this write. Recompute statuses, options and stamp from saved rows.
    saved = _context(company, ctx.row.revision, mode, ctx.year, group, lock=True)
    return dict(message=result, checked=_remember(saved, source), **_plan(saved, source)[0])
