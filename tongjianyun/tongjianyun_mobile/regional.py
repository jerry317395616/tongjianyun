"""Keep independent regulator accounts on read-only, authorized regional sources."""

from collections import defaultdict

import frappe

from tongjianyun.canteen_ops import common as c
from tongjianyun.tongjianyun_supervision import (
    geography,
    menu_access,
    regional_board as board,
)


def schools():
    role, companies = board._scope()
    if not companies:
        return {}
    hidden = set(menu_access.restrictions()[0].get("Page:regional-supervision", ()))
    _, sites = board._schools(role, companies - hidden)
    if frappe.db.table_exists(geography.PROFILE):
        hidden.update(
            frappe.get_all(
                geography.PROFILE,
                filters={"company": board._inside(companies), "disabled": 1},
                pluck="company",
            )
        )
    options = defaultdict(dict)
    for name, (site, _) in sites.items():
        if site.company not in hidden:
            options[site.company][name] = site
    return dict(options)


def snapshot(ctx):
    c.permission(ctx.regional, "请使用独立的监管账号。")
    role, companies = board._scope()
    c.permission(ctx.co in companies)
    _, sites = board._schools(role, {ctx.co})
    c.permission(ctx.id in sites)
    item = sites[ctx.id][1]
    scope = dict(company=board._inside({ctx.co}), canteen=board._inside({ctx.id}))
    span = ("between", [ctx.day, ctx.day])
    board._activity(sites, scope, span, ctx.today)
    board._menus(sites, scope, span, ctx.today)
    return dict(
        metrics={
            "实际就餐人次": item["actual"],
            "已供餐次": item["meals"],
            "留样餐次": item["sampled"],
            "食安检查": item["checks"],
        },
        rows=[
            dict(
                title=x["category"],
                state=x["status"],
                detail="整改期限 " + str(x["due"] or "待定"),
                alert=x["late"],
            )
            for x in item["findings"]
        ],
        note="按监管授权查看所选食堂当日汇总及未销项问题。",
    )
