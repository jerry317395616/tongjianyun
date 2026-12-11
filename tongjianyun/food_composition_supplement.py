"""Offline per-field estimates for gaps in the NLC food composition tables."""

import gzip
import json
from decimal import Decimal, InvalidOperation
from importlib.resources import files


def complete_catalog(pack, nutrients):
    path = files("tongjianyun").joinpath("data", "nlc_nutrition_supplement.json.gz")
    with path.open("rb") as stream, gzip.GzipFile(fileobj=stream) as data:
        supplement = json.load(data)
    if (supplement["basis"] != pack["basis"] or supplement["nlc_version"] != pack["version"]
            or set(supplement["foods"]) != {food["id"] for food in pack["foods"]}):
        raise ValueError("食材营养补充包与原始目录不匹配")
    for food in pack["foods"]:
        estimates = []
        references = []
        for donor_id, assignment in supplement["foods"][food["id"]].items():
            donor = supplement["donors"][donor_id]
            url = f"https://fdc.nal.usda.gov/food-details/{donor_id}/nutrients"
            method = "相近食材每100克可食部参考值"
            factor = Decimal(str(assignment.get("dry_matter_factor", 1)))
            if factor != 1:
                method += f"，按两表干物质比例折算 × {factor}"
            references.append(f"FDC {donor_id} · {donor['name']} · {url}")
            for key in assignment["keys"]:
                if key in food["nutrients"] or key not in nutrients:
                    raise ValueError(f"重复或未知的估算指标 {food['id']}/{key}")
                raw = Decimal(str(donor["nutrients"][key]))
                value = raw * factor
                if not value.is_finite() or value < 0 or factor <= 0:
                    raise ValueError(f"估算数值无效 {food['id']}/{key}")
                label, unit = nutrients[key]
                amount = format(value, "f")
                detail = {"carotene": "；α 与 β 胡萝卜素之和", "vitamin_e": "；α-生育酚",
                          "vitamin_a": "；视黄醇活性当量 RAE"}.get(key, "")
                estimates.append({"group": "参考估算 · USDA SR Legacy 2018", "name": label,
                                  "amount": f"{amount} {unit}", "field": key, "estimated_value": amount,
                                  "source_value": str(raw), "fdc_id": donor_id, "source": donor["name"],
                                  "method": method + detail, "url": url})
                food["nutrients"][key] = amount
        if set(food["nutrients"]) != set(nutrients):
            raise ValueError(f"食材 {food['id']} 缺少营养指标")
        food["source_nutrients"].extend(estimates)
        food["estimate_reference"] = "缺项采用 USDA SR Legacy 2018 参考估算（明细按指标标注）\n" + "\n".join(references)
    pack["version"] = supplement["version"]
    return pack


def estimated_fields(profile):
    """Only carry provenance for the values that still match the recorded estimate."""
    raw = profile.get("source_nutrients")
    if not raw:
        return {}
    try:
        rows = json.loads(raw) if isinstance(raw, str) else raw
    except ValueError:
        return {}
    if not isinstance(rows, list):
        return {}
    matched = {}
    for row in rows:
        if not isinstance(row, dict) or not row.get("fdc_id") or not isinstance(row.get("field"), str):
            continue
        try:
            if Decimal(str(profile.get(row["field"]))) == Decimal(str(row.get("estimated_value"))):
                matched[row["field"]] = row
        except InvalidOperation:
            continue
    return matched
