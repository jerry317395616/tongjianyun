"""Food Groups published on https://nlc.chinanutri.cn/fq/ (2026-11-30)."""

CATALOG_ROOT = "标准食材分类"
SUPPLEMENTAL_GROUP = "其它（官网补充分类）"
UNCLASSIFIED_LEAF = "未分亚类（官网其它）"
FOOD_GROUPS = {
    "谷类及制品": ("小麦", "稻米", "玉米", "大麦", "小米、黄米", "其它"),
    "薯类、淀粉及制品": ("薯类", "淀粉类"),
    "干豆类及制品": ("大豆", "绿豆", "赤豆", "芸豆", "蚕豆", "其它"),
    "蔬菜类及制品": ("根菜类", "鲜豆类", "茄果、瓜菜类", "葱蒜类", "嫩茎、叶、花菜类",
                "水生蔬菜类", "薯芋类", "野生蔬菜类"),
    "菌藻类": ("菌类", "藻类"),
    "水果类及制品": ("仁果类", "核果类", "浆果类", "柑橘类", "热带、亚热带水果", "瓜果类"),
    "坚果、种子类": ("树坚果", "种子"),
    "畜肉类及制品": ("猪", "牛", "羊", "驴", "马", "其它"),
    "禽肉类及制品": ("鸡", "鸭", "鹅", "火鸡", "其它"),
    "乳类及制品": ("液态乳", "奶粉", "酸奶", "奶酪", "奶油", "其它"),
    "蛋类及制品": ("鸡蛋", "鸭蛋", "鹅蛋", "鹌鹑蛋"),
    "鱼虾蟹贝类": ("鱼", "虾", "蟹", "贝", "其它"),
    "婴幼儿食品": ("婴幼儿配方粉", "婴幼儿断奶期辅助食品", "婴幼儿补充食品"),
    "小吃、甜饼": ("小吃", "蛋糕、甜点"),
    "速食食品": ("快餐食品", "方便食品", "休闲食品"),
    "饮料类": ("碳酸饮料", "果汁及其饮料", "蔬菜汁饮料", "含乳饮料", "植物蛋白饮料", "茶叶及茶饮料",
            "固体饮料", "棒冰、冰淇凌", "其它"),
    "含酒精饮料": ("发酵酒", "蒸馏酒", "露酒（配制酒）"),
    "糖、果脯和蜜饯、蜂蜜": ("糖", "糖果", "果脯和蜜饯", "蜂蜜"),
    "油脂类": ("动物油脂", "植物油"),
    "调味品类": ("酱油", "醋", "酱", "腐乳", "咸菜类", "辛香料", "盐、味精及其它"),
}

def catalog_leaf_name(parent, label):
    # Item Group document names must be unique across the ERPNext tree.
    return f"其它（{parent}）" if label == "其它" else label


LEAF_PARENTS = {
    catalog_leaf_name(parent, label): parent
    for parent, children in FOOD_GROUPS.items() for label in children
}
CATALOG_LEAVES = tuple(LEAF_PARENTS)


def available_supplemental_leaf():
    import frappe

    if not frappe.db.exists("Item Group", {"name": SUPPLEMENTAL_GROUP, "parent_item_group": CATALOG_ROOT, "is_group": 1}):
        return None
    # Earlier editions installed the supplemental leaf as 干货 under this same branch.
    for name in ("干货", UNCLASSIFIED_LEAF):
        if frappe.db.exists("Item Group", {"name": name, "parent_item_group": SUPPLEMENTAL_GROUP, "is_group": 0}):
            return name
    return None


def available_catalog_leaves():
    """Only opt in leaves attached to their official parent on this site."""
    import frappe

    rows = frappe.get_all(
        "Item Group", filters={"parent_item_group": ["in", (CATALOG_ROOT, *FOOD_GROUPS)]},
        fields=["name", "parent_item_group", "is_group"], order_by="", limit_page_length=0,
    )
    parents = {row.name for row in rows if row.parent_item_group == CATALOG_ROOT and row.is_group}
    present = {row.name for row in rows if not row.is_group and row.parent_item_group in parents
               and LEAF_PARENTS.get(row.name) == row.parent_item_group}
    return tuple(name for name in CATALOG_LEAVES if name in present)


def create_food_groups(root=None):
    """Create the official tree on the selected site without moving existing groups."""
    import frappe
    from frappe.utils.nestedset import get_root_of

    frappe.only_for("System Manager")
    root = root or get_root_of("Item Group")
    if not root:
        frappe.throw("请先完成物料组的初始化。")
    frappe.db.get_value("Item Group", root, "name", for_update=True)
    nodes = {CATALOG_ROOT: (root, 1)}
    for parent in FOOD_GROUPS:
        nodes[parent] = (CATALOG_ROOT, 1)
        nodes.update({leaf: (parent, 0) for leaf, group in LEAF_PARENTS.items() if group == parent})

    existing = frappe.qb.get_query(
        "Item Group", filters={"name": ["in", list(nodes)]},
        fields=["name", "parent_item_group", "is_group"], for_update=True,
    ).run(as_dict=True)
    existing_names = {row.name for row in existing}
    for row in existing:
        parent, is_group = nodes[row.name]
        if (row.parent_item_group, row.is_group) != (parent, is_group):
            actual = "分组" if row.is_group else "明细"
            expected = "分组" if is_group else "明细"
            frappe.throw(f"物料组「{row.name}」已存在，当前上级为「{row.parent_item_group or '无'}」（{actual}），"
                         f"标准分类要求上级为「{parent}」（{expected}）。请核对后重试。")

    for name, (parent, is_group) in nodes.items():
        if name not in existing_names:
            frappe.get_doc({"doctype": "Item Group", "item_group_name": name,
                            "parent_item_group": parent, "is_group": is_group}).insert()
    return {"created": len(nodes) - len(existing_names), "categories": len(FOOD_GROUPS),
            "subcategories": len(CATALOG_LEAVES)}
