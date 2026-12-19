"""Regional library over shared standard Items. School settings never mutate shared masters."""

from hashlib import sha256
import json
import re

import frappe

from tongjianyun import ingredient_library as lib, food_nutrition as nutrients
from tongjianyun.canteen_ops.common import require, permission
from tongjianyun.food_group_catalog import LEAF_PARENTS, SUPPLEMENTAL_GROUP
from tongjianyun.nutrition_math import NUTRIENTS, mass_in_grams
from tongjianyun.standard_ingredient_list import POLICIES
from tongjianyun.tongjianyun_supervision import (
    directory,
    food_scope as access,
    geography,
    regional_board as board,
)

DETAILS = {
    "display_name": 100,
    "spec": 100,
    "storage": 180,
    "allergens": 220,
    "shelf_days": 5,
}
FIELDS = f"name item_name stock_uom purchase_uom item_group disabled image modified {lib.ALIASES} {lib.PROCUREMENT_POLICY} {lib.REFERENCE_FIELD} {nutrients.STATUS}"
SETTING_FIELDS = "name modified company item_code use_state folder details"


def text(value, label, size=100, required=False):
    value = value or ""
    require(
        isinstance(value, str)
        and len(value.strip()) <= size
        and not re.search(r"[<>\x00-\x08]", value)
        and (not required or value.strip()),
        f"请核对{label}，最多 {size} 字。",
    )
    return value.strip()


def details(data):
    require(isinstance(data, dict), "请核对补充资料。")
    values = {
        k: text(data.get(k), "食材资料", size)
        for k, size in DETAILS.items()
        if data.get(k)
    }
    days = values.get("shelf_days")
    require(
        not days or days.isascii() and days.isdigit() and 0 < int(days) <= 36500,
        "保质期须为正整数天。",
    )
    return values


def version(row):
    return str(row.modified) if row else ""


def check_version(row, expected):
    require(version(row) == expected, "记录已变动，请刷新后重新核对。")


def digest(value):
    return sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False, default=str).encode()
    ).hexdigest()


def setting(company, code):
    name = digest([company, code])
    if frappe.db.exists(access.SETTING, name):
        return frappe.get_doc(access.SETTING, name, for_update=True)
    return None


def save_setting(company, code, row, **changes):
    if not row:
        row = frappe.new_doc(access.SETTING)
        row.update(
            dict(
                company=company,
                item_code=code,
                setting_key=digest([company, code]),
                use_state="继承" if company else "共享",
            )
        )
    row.update(changes)
    row.save(ignore_permissions=True)
    return row


def folders(company):
    return [
        dict(
            id=r.name,
            title=r.category_name,
            parent=r.standard_group,
            disabled=bool(r.disabled),
            sort=r.sort_index or 0,
            version=version(r),
        )
        for r in board._rows(
            access.FOLDER,
            dict(company=company),
            "name category_name standard_group disabled sort_index modified",
        )
    ]


def group_options():
    return [
        dict(id=k, parent=LEAF_PARENTS.get(k, SUPPLEMENTAL_GROUP))
        for k in lib.ingredient_groups()
    ]


def _settings(company):
    rows = board._rows(
        access.SETTING, dict(company=board._inside([company, ""])), SETTING_FIELDS
    )
    return {(r.company or "", r.item_code): r for r in rows}


def _controlled(global_row):
    return bool(global_row and global_row.use_state == "指定学校")


def visible(global_row, local_row, admin):
    return (
        admin
        or not _controlled(global_row)
        or bool(local_row and local_row.use_state in ("停用", "启用"))
    )


def _food(r, settings, company, admin, local):
    base = settings.get(("", r.name))
    own = settings.get((company, r.name))
    if not visible(base, own, admin):
        return None
    state = own.use_state if own else "继承"
    enabled = not r.disabled and (
        state == "启用" or state == "继承" and not _controlled(base)
    )
    if local and not enabled:
        return None
    default = json.loads(base.details or "{}") if base else {}
    custom = json.loads(own.details or "{}") if own else {}
    return dict(
        code=r.name,
        title=r.item_name,
        unit=r.stock_uom,
        purchase_unit=r.purchase_uom,
        group=r.item_group,
        folder=own.folder if own else "",
        image=r.image,
        enabled=bool(enabled),
        state=state,
        disabled=bool(r.disabled),
        policy=r.get(lib.PROCUREMENT_POLICY),
        aliases=r.get(lib.ALIASES) or "",
        status=r.get(nutrients.STATUS) or nutrients.MISSING,
        origin="区域新品"
        if _controlled(base)
        else "内置标准"
        if r.get(lib.REFERENCE_FIELD)
        else "已有食材",
        details={**default, **custom},
        custom=custom,
        base=default,
        version=version(own),
        master_version=version(r),
        base_version=version(base),
    )


def _item(code, company, admin, local=False):
    require(isinstance(code, str) and 0 < len(code) <= 140, "请选择食材。")
    row = frappe.db.get_value(
        "Item", dict(name=code, **{lib.MARKER: 1}), FIELDS.split(), as_dict=True
    )
    permission(row)
    rows = board._rows(
        access.SETTING,
        dict(company=board._inside([company, ""]), item_code=code),
        SETTING_FIELDS,
    )
    result = _food(
        row, {(r.company or "", r.item_code): r for r in rows}, company, admin, local
    )
    permission(result)
    return result


def _portal(company):
    row = frappe.db.get_value(
        access.ACCESS,
        dict(company=company),
        ["name", "enabled", "modified"],
        as_dict=True,
    )
    return dict(enabled=bool(row and row.enabled), version=version(row))


@frappe.whitelist(methods=["GET"])
def dashboard(company="", local=0):
    from tongjianyun.tongjianyun_supervision.food_proposals import listing

    local = str(local) == "1"
    schools, admin = access.scope(local)
    if not schools:
        return dict(schools=[])
    company = company or next(iter(schools))
    access.eligible(schools, company)
    settings = _settings(company)
    items = [
        item
        for row in board._rows("Item", {lib.MARKER: 1}, FIELDS)
        if (item := _food(row, settings, company, admin, local))
    ]
    groups = folders(company)
    refs = {code: r for (co, code), r in settings.items() if co == company}
    for g in groups:
        g["used"] = sum(r.folder == g["id"] for r in refs.values())
    units = [
        u
        for u in frappe.get_all(
            "UOM",
            filters={"enabled": 1, "must_be_whole_number": 0},
            pluck="name",
            order_by="name",
        )
        if mass_in_grams(u)
    ]
    areas = (
        [
            dict(id=key, title=a["label"])
            for key, a in geography.paths().items()
            if not a["disabled"] and any(key in sc["areas"] for sc in schools.values())
        ]
        if not local
        else []
    )
    return dict(
        company=company,
        admin=admin,
        local=local,
        schools=list(schools.values()),
        areas=areas,
        foods=items,
        folders=sorted(groups, key=lambda f: (f["sort"], f["title"])),
        groups=group_options(),
        policies=list(POLICIES),
        units=units,
        portal=_portal(company) if admin else None,
        nutrients=[dict(key=k, label=v[0], unit=v[1]) for k, v in NUTRIENTS.items()],
        proposals=listing(company, schools[company]["rights"], admin, local),
    )


@frappe.whitelist(methods=["GET"])
def nutrition(company, code, local=0):
    local = str(local) == "1"
    schools, admin = access.scope(local)
    access.eligible(schools, company)
    _item(code, company, admin, local)
    profile = nutrients.approved_profiles([code]).get(code)
    if not profile:
        return dict(profile="", values={}, estimates=[], source="")
    return dict(
        profile=profile.name,
        values={k: profile.get(k) for k in NUTRIENTS},
        estimates=list(profile.estimates),
        provenance=[
            dict(
                label=NUTRIENTS[k][0],
                donor=row.get("source"),
                ref=row.get("fdc_id"),
                method=row.get("method"),
            )
            for k, row in profile.estimates.items()
            if k in NUTRIENTS
        ],
        source=profile.source_reference or "",
    )


@frappe.whitelist(methods=["POST"])
def portal(company, enabled, stamp=""):
    directory._locked()
    schools, admin = access.scope()
    permission(admin)
    access.eligible(schools, company)
    require(str(enabled) in ("0", "1"), "请核对申请入口。")
    current = _portal(company)
    require(stamp == current["version"], "学校授权已更新，请刷新。")
    key = frappe.db.get_value(access.ACCESS, dict(company=company), "name")
    doc = frappe.get_doc(access.ACCESS, key) if key else frappe.new_doc(access.ACCESS)
    doc.update(dict(company=company, enabled=int(enabled)))
    doc.save(ignore_permissions=True)
    directory._event(
        "食材库申请入口", company, "已开放" if int(enabled) else "已关闭", company
    )
    return True


@frappe.whitelist(methods=["POST"])
def save_folder(data):
    directory._locked()
    data = directory._object(data)
    schools, _ = access.scope()
    co = data.get("company")
    access.eligible(schools, co, "food_edit")
    old = data.get("id")
    rows = folders(co)
    permission(not old or any(r["id"] == old for r in rows))
    doc = frappe.get_doc(access.FOLDER, old, for_update=True) if old else None
    check_version(doc, data.get("version", ""))
    title = text(data.get("title"), "分类名称", 60, True)
    group = data.get("parent")
    require(group in {g["parent"] for g in group_options()}, "请指定所属标准大类。")
    index = str(data.get("sort", 0))
    require(
        index.isascii() and index.isdigit() and 0 <= int(index) <= 9999,
        "分类排序须为 0 至 9999 之间的整数。",
    )
    require(
        lib.name_key(title)
        not in {lib.name_key(g) for row in group_options() for g in row.values()}
        and not any(
            lib.name_key(f["title"]) == lib.name_key(title) and f["id"] != old
            for f in rows
        ),
        "已有同名分类，请使用其他名称。",
    )
    additional = data.get("additional", [])
    require(
        isinstance(additional, list)
        and all(isinstance(c, str) for c in additional)
        and len(set(additional)) == len(additional)
        and co not in additional
        and not (additional and old),
        "批量新增时请选择不同的学校。",
    )
    for target in additional:
        access.eligible(schools, target, "food_edit")
    if additional:
        existing = board._rows(
            access.FOLDER, dict(company=board._inside(additional)), "category_name"
        )
        require(
            not any(
                lib.name_key(row.category_name) == lib.name_key(title)
                for row in existing
            ),
            "目标学校已有同名分类，请调整范围后重试。",
        )
    if old and (data.get("remove") or group != doc.standard_group):
        require(
            not frappe.db.exists(access.SETTING, dict(folder=old)),
            "该分类仍有食材，请先转移后再删除或调整上级。",
        )
    if old and data.get("remove"):
        frappe.delete_doc(access.FOLDER, old, ignore_permissions=True)
        directory._event("删除食材分类", old, title, co)
        return True
    for target in [co, *additional]:
        folder = doc or frappe.new_doc(access.FOLDER)
        folder.update(
            dict(
                company=target,
                category_name=title,
                standard_group=group,
                disabled=int(bool(data.get("disabled"))),
                sort_index=int(index),
            )
        )
        folder.save(ignore_permissions=True)
        directory._event("维护食材分类", folder.name, title, target)
        if target == co:
            result = folder.name
    return result


@frappe.whitelist(methods=["POST"])
def save_food(data):
    directory._locked()
    data = directory._object(data)
    schools, admin = access.scope()
    co, code = data.get("company"), data.get("code")
    access.eligible(schools, co, "food_edit")
    _item(code, co, admin)
    shared = data.get("shared") is True
    permission(not shared or admin)
    target = "" if shared else co
    row = setting(target, code)
    check_version(row, data.get("version", ""))
    values = details(data.get("details"))
    if shared:
        item = frappe.get_doc("Item", code, for_update=True)
        check_version(item, data.get("master_version"))
        require(
            item.get(lib.MARKER)
            and data.get("group") in lib.ingredient_groups()
            and data.get("policy") in POLICIES,
            "请核对标准分类和采购方式。",
        )
        title = text(data.get("title"), "食材名称", 140, True)
        aliases = text(data.get("aliases"), "别名", 1000)
        if (item.item_name, item.get(lib.ALIASES) or "") != (title, aliases):
            from tongjianyun.tongjianyun_supervision.food_proposals import check_unique

            check_unique(title, aliases, code)
        image = text(data.get("image"), "图片地址", 140)
        if image != (item.image or ""):
            require(
                not image
                or (
                    re.fullmatch(
                        r"/files/[^/?#\\]+\.(?:png|jpg|jpeg|webp)", image, re.I
                    )
                    and frappe.db.exists("File", dict(file_url=image, is_private=0))
                ),
                "请使用已上传的公开食材图片。",
            )
            item.image = image
        if data.get("group") != item.item_group:
            require(
                not frappe.db.exists(
                    access.SETTING, dict(item_code=code, folder=["is", "set"])
                ),
                "该食材有校内分类，请先移回标准分类。",
            )
        item.update(
            dict(
                item_name=title,
                item_group=data["group"],
                **{lib.PROCUREMENT_POLICY: data["policy"], lib.ALIASES: aliases},
            )
        )
        item.save()
    save_setting(target, code, row, details=json.dumps(values, ensure_ascii=False))
    directory._event(
        "维护共享食材" if shared else "维护校内食材", code, "更新食材档案", co
    )
    return True


def _batch(data, schools, admin):
    companies, codes, action = (
        data.get("companies"),
        data.get("codes"),
        data.get("action"),
    )
    require(action in ("启用", "停用", "继承", "分类"), "请核对操作方式。")
    for group in (companies, codes):
        require(
            isinstance(group, list)
            and group
            and all(isinstance(k, str) and 0 < len(k) <= 140 for k in group)
            and len(set(group)) == len(group),
            "请选择学校和食材，且不要重复。",
        )
    require(len(companies) * len(codes) <= 3000, "一次最多办理 3000 条分校设置。")
    for co in companies:
        access.eligible(schools, co, "food_edit" if action == "分类" else "food_assign")
    catalog = board._rows(
        "Item",
        dict(name=board._inside(codes), **{lib.MARKER: 1}),
        "name disabled item_group modified",
    )
    require(len(catalog) == len(codes), "食材已变动，请刷新。")
    if action == "启用":
        require(not any(i.disabled for i in catalog), "存在共享档案已停用的食材。")
    folder = data.get("folder") or ""
    if action == "分类":
        require(len(companies) == 1, "校内分类请逐校设置。")
        if folder:
            selected = next(
                (
                    f
                    for f in folders(companies[0])
                    if f["id"] == folder and not f["disabled"]
                ),
                None,
            )
            require(
                selected
                and all(
                    LEAF_PARENTS.get(i.item_group, SUPPLEMENTAL_GROUP)
                    == selected["parent"]
                    for i in catalog
                ),
                "只能转入同一标准大类下的启用分类。",
            )
    else:
        require(not folder, "食材下发请勿同时调整分类。")
    rows = board._rows(
        access.SETTING,
        dict(company=board._inside(["", *companies]), item_code=board._inside(codes)),
        SETTING_FIELDS,
    )
    by_key = {(r.company or "", r.item_code): r for r in rows}
    changes = []
    for code in codes:
        base = by_key.get(("", code))
        for co in companies:
            own = by_key.get((co, code))
            permission(
                visible(base, own, admin),
                "未获该校新品的分配权限，请由管理员首次下发。",
            )
            if action == "分类":
                if (own.folder or "" if own else "") == folder:
                    continue
            elif action == (own.use_state if own else "继承"):
                continue
            changes.append((co, code))
    token = digest(
        [
            companies,
            codes,
            action,
            folder,
            [(i.name, i.modified) for i in catalog],
            [(r.name, r.modified) for r in rows],
        ]
    )
    return changes, token


@frappe.whitelist(methods=["POST"])
def batch(data, token=""):
    directory._locked()
    schools, admin = access.scope()
    data = directory._object(data)
    changes, signature = _batch(data, schools, admin)
    if not token:
        return dict(token=signature, count=len(changes))
    require(token == signature, "适用学校或食材已变化，请重新预览。")
    action = data["action"]
    for co, code in changes:
        fields = (
            dict(folder=data.get("folder") or "")
            if action == "分类"
            else dict(use_state=action)
        )
        save_setting(co, code, setting(co, code), **fields)
    for co in sorted({co for co, _ in changes}):
        directory._event(
            "学校食材管理",
            co,
            f"{action} · {sum(c == co for c, _ in changes)} 种食材",
            co,
        )
    return len(changes)
