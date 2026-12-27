"""Install Tongjianyun module shortcuts and update only shipped site defaults."""

from frappe.desk.doctype.dock.dock import get_dock, resolve_app_dock, save_site_dock

APP = "tongjianyun"
ICONS = {
    "膳食与食堂": "chef-hat",
    "区域监管中心": "shield-check",
    "智慧食堂驾驶舱": "gauge",
    "学校管理中心": "graduation-cap",
    "第三方集成中心": "puzzle",
    "AI 智能巡检中心": "scan",
    "AI 智能管理中心": "bot",
    "AI 视觉核验中心": "scan-eye",
    "移动工作台": "smartphone",
}
_PREVIOUS = {
    "膳食与食堂": "utensils",
    "区域监管中心": "chart-bar",
    "智慧食堂驾驶舱": "chart-bar",
    "学校管理中心": "school",
    "第三方集成中心": "plug",
}


def sync_site_dock(shell=None):
    """Refresh existing site shortcuts. Only an installing module asks to be added."""
    dock = get_dock(APP)
    rows = [item.as_dict() for item in dock.items] if dock else []
    changed = False
    for row in rows:
        name = row.get("link_to")
        if row.get("link_type") == "Sidebar" and name in _PREVIOUS and row.get("icon") == _PREVIOUS[name]:
            row["icon"] = ICONS[name]
            changed = True

    if shell and not any(row.get("link_type") == "Sidebar" and row.get("link_to") == shell for row in rows):
        entries = resolve_app_dock(APP, upto="site", gated=False)
        if not any(row["link_type"] == "Sidebar" and row["link_to"] == shell for row in entries):
            if not dock:
                rows = list(entries)
            rows.append(dict(link_type="Sidebar", link_to=shell, title=shell, icon=ICONS[shell], added=1))
            changed = True
    if changed:
        save_site_dock(APP, rows)
