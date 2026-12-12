"""Meal structure and rotation shared by trial menus and real weekly drafts."""
from collections import Counter
from copy import deepcopy
from hashlib import sha256
from unicodedata import normalize

AGES = ("2～3岁", "4～5岁", "6岁", "3～6岁")
STRUCTURE = {
    "早餐": {"主食": 1, "蛋奶": 1, "蔬果": 0},
    "早点": {"水果": 1, "乳品": 0},
    "午餐": {"主食": 1, "荤菜": 1, "素菜": 1, "汤羹": 1},
    "午点": {"点心": 1, "乳品": 1, "水果": 0},
    "晚餐": {"主食": 1, "荤菜": 1, "素菜": 1, "汤羹": 1},
}
# Explicit ingredient / preparation descriptions. A kitchen still checks the actual product and process.
EXCLUDED = ("四季豆", "菜豆(鲜", "菜豆[", "鲜黄花菜", "黄花菜(鲜", "野生菌", "野生蘑菇",
            "发芽土豆", "发芽马铃薯", "冷荤", "冷加工糕点", "生食类", "生鱼片", "刺身", "生腌",
            "亚硝酸盐", "亚硝酸钠", "亚硝酸钾", "散装食用油", "散装食盐")


def default_rule():
    return dict(days=list(range(5)), slots=list(STRUCTURE)[:4], shape=deepcopy(STRUCTURE),
                no_repeat=True, protein_rotation=True)


def canonical_age(text):
    value = normalize("NFKC", text or "").replace(" ", "")
    separators = str.maketrans({"~": "-", "至": "-", "—": "-", "–": "-"})
    return value.translate(separators).replace("岁-", "-")


def validate_rule(config):
    def subset(values, allowed):
        return isinstance(values, list) and bool(values) and all(v in allowed for v in values) and len(set(values)) == len(values)

    if not isinstance(config, dict) or set(config) != set(default_rule()):
        raise ValueError("配餐规则格式有误。")
    days, slots, shape = config["days"], config["slots"], config["shape"]
    if not subset(days, range(5)) or any(type(d) is not int for d in days) or not subset(slots, tuple(STRUCTURE)):
        raise ValueError("请至少选择一个有效供餐日和一个餐次。")
    if not isinstance(shape, dict) or set(shape) != set(STRUCTURE):
        raise ValueError("餐次设置不完整。")
    for slot, parts in STRUCTURE.items():
        row = shape[slot]
        if (not isinstance(row, dict) or set(row) != set(parts)
                or any(type(n) is not int or not 0 <= n <= 3 for n in row.values())):
            raise ValueError("每类菜品可选 0 到 3 道。")
        if slot in slots and not sum(row.values()):
            raise ValueError(f"{slot}至少需要一项搭配。")
    if any(type(config[key]) is not bool for key in ("no_repeat", "protein_rotation")):
        raise ValueError("请选择有效的轮换偏好。")
    return dict(config, days=sorted(days), slots=[s for s in STRUCTURE if s in slots])


def describe_recipe(label, method, category, ingredients):
    """Ingredients are in descending net mass, with their canonical group ancestors."""
    text = normalize("NFKC", " ".join([label, method or "", *(r[0] for r in ingredients)]))
    if not ingredients or any(word in text for word in EXCLUDED):
        return None
    groups = set().union(*(r[1] for r in ingredients))
    dairy = "乳类及制品" in groups
    egg = "蛋类及制品" in groups
    parts = {category}
    if category in ("水果", "素菜"):
        parts.add("蔬果")
    if dairy and category == "饮品":
        parts.update(("乳品", "蛋奶"))
    if egg and category in ("荤菜", "汤羹", "其他") and "蛋类及制品" in ingredients[0][1]:
        parts.add("蛋奶")
    protein = ""
    for _, ancestry in ingredients:
        if "鱼虾蟹贝类" in ancestry:
            protein = "水产"
        elif "禽肉类及制品" in ancestry or "畜肉类及制品" in ancestry:
            protein = next((p for p in ("鸡", "鸭", "鹅", "猪", "牛", "羊", "火鸡") if p in ancestry), "肉类")
        elif "蛋类及制品" in ancestry:
            protein = "蛋"
        if protein:
            break
    return parts, protein


def arrange(rule, days, serving, current, pool, overrides=None, supplement=None, *, eligible=None, priority=None,
            optimize=None):
    overrides = overrides or {}
    accepted_overrides = set()
    cells, previous, use = [], {}, Counter()
    by_name = {r["label"]: r for r in pool}
    by_item = {r["item"]: r for r in pool}
    for index, day in enumerate(days):
        for slot in STRUCTURE:
            key = f"{day}|{slot}"
            cell = dict(key=key, day=day, slot=slot, dishes=[])
            cells.append(cell)
            existing = current.get(key, {})
            names = existing.get("menu") or ""
            if existing.get("stopped") or day not in serving:
                cell.update(status="停餐")
                continue
            current_dishes = []
            if names:
                labels = names.split("、")
                current_dishes = [by_name.get(n, {"label": n}) for n in labels]
                if key != supplement:
                    cell.update(status="已编排", menu=names, source=existing.get("source"))
                    previous[slot] = current_dishes
                    use.update(labels)
                    continue
                if "items" in existing:
                    current_dishes = [by_item.get(i, {"item": i}) for i in existing["items"]]
            if index not in rule["days"] or slot not in rule["slots"]:
                cell.update(status="未选用")
                continue
            prior = previous.get(slot, [])
            prior_names = {r["label"] for r in prior}
            proteins = {r.get("protein") for r in prior if r.get("category") == "荤菜"}
            chosen = current_dishes[:]
            shape = rule["shape"][slot].copy()
            if key == supplement:
                unclassified = 0
                for dish in current_dishes:
                    parts = dish.get("parts")
                    if not parts:
                        unclassified += 1
                        continue
                    matched = next((category for category in shape if shape[category] and category in parts), None)
                    if matched:
                        shape[matched] -= 1
                cell.update(missing_parts={category: count for category, count in shape.items() if count},
                            unclassified=unclassified)
            cell["status"] = "可填入"
            # A pinned later serving of the same category must remain selectable.
            reserved = {bom: part for part, bom in overrides.items() if part.startswith(key + "|")}
            for category, quantity in shape.items():
                for seq in range(quantity):
                    part = f"{key}|{category}|{seq}"
                    options = [r for r in pool if slot in r["slots"] and category in r["parts"]
                               and reserved.get(r["bom"], part) == part
                               and (eligible is None or eligible(day, r))
                               and all(r["item"] != old.get("item") and r["label"] != old.get("label") for old in chosen)]
                    def score(r):
                        repeat = rule["no_repeat"] and r["label"] in prior_names
                        same = rule["protein_rotation"] and category == "荤菜" and r["protein"] and r["protein"] in proteins
                        nutrient = priority(day, slot, r, chosen) if priority else 0
                        base = (nutrient, int(repeat), int(bool(same)))
                        preference = optimize.rank(day, part, r, chosen, use, base) if optimize else base
                        return (*preference, use[r["label"]],
                                sha256(f"{part}:{r['item']}".encode()).hexdigest())
                    options.sort(key=score)
                    selected = next((r for r in options if r["bom"] == overrides.get(part)), None)
                    if part in overrides:
                        if not selected:
                            raise ValueError("换菜候选已更新，请重新试排。")
                        accepted_overrides.add(part)
                    selected = selected or next(iter(options), None)
                    if selected:
                        chosen.append(selected)
                    else:
                        cell["status"] = "待补充"
                    def option(r):
                        reason = [f"符合{slot}的{category}搭配"]
                        if priority and priority(day, slot, r, current_dishes) < 0:
                            reason.append("有助于补足已配置的营养指标")
                        if prior and rule["no_repeat"] and r["label"] not in prior_names:
                            reason.append("上个供餐日同餐未选")
                        if proteins and rule["protein_rotation"] and category == "荤菜" and r["protein"] and r["protein"] not in proteins:
                            reason.append(f"轮换为{r['protein']}")
                        if optimize:
                            reason.extend(optimize.reasons(day, r))
                        return dict(bom=r["bom"], item=r["item"], label=r["label"], image=r.get("image"), reason=" · ".join(reason))
                    cell["dishes"].append(dict(part=part, category=category, selected=option(selected) if selected else None,
                                               choices=[option(r) for r in options if r != selected]))
            selected_labels = {r["label"] for r in chosen if r.get("label")}
            for dish in cell["dishes"]:
                dish["choices"] = [r for r in dish["choices"] if r["label"] not in selected_labels][:3]
            if current_dishes and key == supplement:
                previous[slot] = [dish for dish in current_dishes if dish.get("label")]
                use.update(dish["label"] for dish in previous[slot])
            elif cell["status"] == "可填入":
                previous[slot] = chosen
                use.update(r["label"] for r in chosen)
    if set(overrides) != accepted_overrides:
        raise ValueError("餐次已变动，请重新试排。")
    return cells
