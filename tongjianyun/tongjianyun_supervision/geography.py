"""The same administrative boundaries apply to the register and the three boards."""

import re

import frappe

from tongjianyun.canteen_ops.common import require, permission

AREA = "Tongjianyun School Area"
PROFILE = "Tongjianyun School Profile"
LEVELS = ("省级", "市级", "区县", "乡镇街道")


def paths():
    rows = frappe.get_all(AREA, fields=["name", "area_title", "area_level", "parent_code", "disabled", "modified"])
    index = {r.name: r for r in rows}
    result = {}
    for row in rows:
        chain = []
        current = row
        while current:
            require(len(chain) < len(LEVELS), "行政区划存在循环或层级错误。")
            chain.insert(0, current)
            current = index.get(current.parent_code)
        require([r.area_level for r in chain] == list(LEVELS[: len(chain)]), "请先补全上级行政区划。")
        result[row.name] = dict(
            code=row.name,
            title=row.area_title,
            parent=row.parent_code or "",
            level=row.area_level,
            label=" / ".join(r.area_title for r in chain),
            disabled=bool(row.disabled),
            version=str(row.modified),
            codes=[r.name for r in chain],
            city=chain[1].area_title if len(chain) > 1 else "",
            district=chain[2].area_title if len(chain) > 2 else "",
        )
    return result


def locations(companies):
    if not companies:
        return {}
    rows = frappe.get_all(PROFILE, filters={"company": ["in", list(companies)]}, fields=["company", "area"])
    areas = paths() if rows else {}
    return {r.company: areas[r.area] for r in rows if r.area in areas}


def check_boundaries(role, schools, places):
    """Compare codes when available. Preserve strict checks for legacy canteen-only schools."""
    if role not in ("市级监管员", "区县监管员") or not schools:
        return
    district = role == "区县监管员"
    names, codes = set(), set()
    msg = "请核对授权学校的市、区县和食堂档案，不能缺少辖区或跨辖区授权。"
    for key, school in schools.items():
        place = places.get(key)
        if place:
            permission(len(place["codes"]) >= (3 if district else 2), msg)
            codes.add(tuple(place["codes"][: 3 if district else 2]))
            names.add((place["city"], place["district"] if district else ""))
        else:
            permission(school["sites"], msg)
        for site in school["sites"]:
            city, county = site["city"], site["district"]
            if place:
                permission(
                    (not city or city == place["city"])
                    and (not district or not county or county == place["district"]),
                    msg,
                )
            else:
                permission(city and (county or not district), msg)
                names.add((city, county if district else ""))
    permission(len(names) == 1 and len(codes) <= 1, msg)


def save_area(data):
    code, title, parent = (data.get(k, "") for k in ("code", "title", "parent"))
    require(
        all(isinstance(v, str) for v in (code, title, parent)) and re.fullmatch(r"[0-9]{2,12}", code),
        "区划代码请填写 2 至 12 位数字。",
    )
    title = title.strip()
    require(title and len(title) <= 64 and not any(c in title for c in "\n\r<>/"), "请填写正确的区划名称。")
    areas = paths()
    old = areas.get(code)
    require((old or {}).get("version", "") == data.get("version", ""), "区划已存在或被更新，请刷新。")
    require(not old or old["parent"] == parent, "已有区划不能变更上级。")
    require(not parent or (parent in areas and not areas[parent]["disabled"]), "请选择有效的上级区划。")
    depth = len(areas[parent]["codes"]) if parent else 0
    require(depth < len(LEVELS), "乡镇街道下不能再建区划。")
    require(
        not any(a["title"] == title and a["parent"] == parent and a["code"] != code for a in areas.values()),
        "同一层级已存在该区划。",
    )
    disabled = data.get("disabled", False)
    require(isinstance(disabled, bool), "请检查区划状态。")
    if old and title != old["title"]:
        children = [a["code"] for a in areas.values() if code in a["codes"]]
        require(
            not frappe.db.exists(PROFILE, {"area": ["in", children]}), "关联学校正在使用此区划，不能直接改名。"
        )
    if disabled:
        require(
            old
            and not any(a["parent"] == code and not a["disabled"] for a in areas.values())
            and not frappe.db.exists(PROFILE, {"area": code}),
            "请先处理下级区划和已关联的学校。",
        )
    doc = frappe.get_doc(AREA, code) if old else frappe.new_doc(AREA)
    doc.update(
        dict(
            area_code=code, area_title=title, parent_code=parent, area_level=LEVELS[depth], disabled=int(disabled)
        )
    )
    doc.save(ignore_permissions=True)
    return code, title, "停用区划" if disabled else ("更新区划" if old else "新增区划")
