"""Extract printed evidence locally. Only the fixed vocabulary in hints() may leave the site."""

import re
from datetime import date
from unicodedata import normalize


TITLES = {
    "健康证": (
        "从业人员健康合格证明",
        "从业人员健康检查合格证明",
        "从业人员健康证明",
        "健康合格证",
        "健康证明",
        "健康证",
    ),
    "培训合格证": ("培训合格证明", "培训合格证", "培训证书"),
    "职业资格证书": ("职业资格证书", "职业技能等级证书", "厨师证", "厨师职业资格证"),
    "食品经营许可证": ("食品经营许可证", "食品经营许可证明"),
    "营业执照": ("营业执照",),
    "检验检疫证明": ("检验检疫证明", "动物检疫合格证明", "肉品品质检验合格证", "检验合格证明"),
    "供应商资质": ("供应商资质", "供应商资质证书", "供应商资质证明"),
}
LABELS = {
    "holder": ("持证人姓名", "姓名", "持证人"),
    "credential_number": (
        "统一社会信用代码",
        "资格证书编号",
        "健康证号",
        "证件编号",
        "证照编号",
        "许可证编号",
        "许可证号",
        "证书编号",
        "证书号码",
        "证书号",
        "证号",
        "编号",
        "注册号",
    ),
    "issuer": (
        "发证机构",
        "发证机关",
        "签发机关",
        "签发机构",
        "签发单位",
        "发证单位",
        "发证部门",
        "登记机关",
        "颁发单位",
        "体检机构",
        "体检单位",
        "检查单位",
    ),
    "from_date": (
        "有效期自",
        "有效期起",
        "起始日期",
        "发证日期",
        "发证时间",
        "签发日期",
        "颁发日期",
        "发证日",
    ),
    "to_date": (
        "有效期至",
        "有效截至",
        "有效期截止",
        "有效截止日期",
        "有效至",
        "到期日期",
        "截止日期",
        "失效日期",
    ),
    "period": ("营业期限", "有效期限", "有效期"),
    "credential_scope": (
        "适用岗位",
        "职业名称",
        "职业工种",
        "工种",
        "从业类别",
        "从业范围",
        "经营项目",
        "经营范围",
        "岗位",
    ),
    "ignore": (
        "身份证件号码",
        "身份证号码",
        "身份证编号",
        "身份证号",
        "身份证",
        "公民身份号码",
        "证件号码",
        "出生日期",
        "联系电话",
        "电话",
        "性别",
        "民族",
        "地址",
        "住所",
        "年龄",
        "体检日期",
        "健康检查日期",
        "检查日期",
        "法定代表人",
        "成立日期",
        "工作单位",
        "证件类型",
        "二维码",
        "证照名称",
    ),
}
FIELD_NAMES = ("credential_type", "credential_number", "issuer", "from_date", "to_date", "credential_scope")
KEYS = {label: key for key, labels in LABELS.items() for label in labels}
SPLIT = re.compile("(" + "|".join(sorted(KEYS, key=len, reverse=True)) + ")")
DATES = re.compile(r"(?<!\d)((?:19|20)\d\d)[./年-](\d\d?)[./月-](\d\d?)日?(?!\d)")
PERSONAL = re.compile(r"(?<!\d)(?:\d{17}[\dXx]|\d{15}|1[3-9]\d{9})(?!\d)")
ORG = re.compile(
    r"医院|中心|卫生院|部门|协会|委员会|管理局|监督局|监管局|研究所|学校|学院|检疫站|防疫站|卫生所|疾控局"
)
NUMBER = re.compile(r"[A-Za-z0-9\u4e00-\u9fff()./_-]{4,80}")


def clean(value):
    return re.sub(r"\s+", "", normalize("NFKC", str(value))).strip(":,。;、")


def dates(value):
    result = []
    for match in DATES.finditer(value):
        try:
            result.append(date(*map(int, match.groups())).isoformat())
        except ValueError:
            return []
    return result


def titles(value):
    return {key for key, variants in TITLES.items() if any(word in value for word in variants)}


def check(field, value):
    if not isinstance(value, str):
        return ""
    value = clean(value)
    if not value or len(value) > 140 or re.search(r"[<>{}\x00-\x1f]", value):
        return ""
    if field in ("from_date", "to_date"):
        found = dates(value)
        return found[0] if len(found) == 1 else ""
    if field == "credential_number":
        if PERSONAL.search(value) and not (
            re.fullmatch(r"[0-9A-Z]{18}", value) and re.search("[A-WYZ]", value)
        ):
            return ""
        return value if NUMBER.fullmatch(value) and re.search(r"\d", value) and not dates(value) else ""
    if PERSONAL.search(value) or "身份证" in value:
        return ""
    if field == "holder":
        return (
            value
            if re.fullmatch(r"[\u4e00-\u9fff·]{2,12}", value) and not ORG.search(value) and not titles(value)
            else ""
        )
    if field in ("issuer", "credential_scope"):
        return value if len(value) >= 2 and not dates(value) else ""
    if field == "credential_type":
        found = titles(value)
        return found.pop() if len(found) == 1 else ""
    return ""


def tokenize(lines):
    """Split merged OCR fields and discard identity, phone, address and unrelated date fields."""
    tokens = []
    skip = False
    for raw in lines[:120]:
        parts = SPLIT.split(clean(raw)[:240])
        first = clean(parts[0])
        if first and not skip and not PERSONAL.search(first):
            tokens.append(("", first))
        if first:
            skip = False
        for label, part in zip(parts[1::2], parts[2::2]):
            value = clean(part)
            field = KEYS[label]
            skip = field == "ignore" and not value
            if field != "ignore":
                tokens.append((field, value))
            else:
                tokens.append(("ignore", ""))
    return tokens[:160]


def hints(tokens):
    """No literal OCR strings, numbers, lengths, IDs or media are included."""
    rows = []
    for field, value in tokens:
        kind = "blank"
        if value:
            if titles(value):
                kind = "title"
            elif dates(value):
                kind = "range" if len(dates(value)) == 2 else "date"
            elif ORG.search(value):
                kind = "agency"
            elif check("credential_number", value):
                kind = "code"
            elif check("holder", value):
                kind = "short_text"
            else:
                kind = "text"
        rows.append([len(rows), field, kind])
    return rows


def resolve(tokens, mapping=None):
    """A model can only point to a compatible nearby value of a printed field."""
    mapping = mapping if isinstance(mapping, dict) else {}
    observed = {}

    def add(key, value):
        value = check(key, value)
        if value:
            observed.setdefault(key, set()).add(value)

    for i, (field, value) in enumerate(tokens):
        if not field:
            for title in titles(value):
                add("credential_type", title)
            continue
        if field == "ignore":
            continue
        if not value:
            n = mapping.get(field)
            if type(n) is int and i < n <= i + 5 and n < len(tokens) and not tokens[n][0]:
                if not any(t[0] == "ignore" for t in tokens[i + 1 : n]):
                    candidate = tokens[n][1]
                    if field not in ("issuer", "credential_scope") or (
                        field == "issuer" and ORG.search(candidate)
                    ):
                        value = candidate
            if not value and i + 1 < len(tokens) and not tokens[i + 1][0]:
                value = tokens[i + 1][1]
        found = dates(value)
        if field in ("period", "from_date") and len(found) == 2:
            add("from_date", found[0])
            add("to_date", found[1])
        elif field == "period":
            if len(found) == 1 and value.startswith("至"):
                add("to_date", value)
        else:
            add(field, value)
    if any(len(observed.get(k, ())) > 1 for k in ("holder", "credential_number", "credential_type")):
        return {}, ["该页可能包含多份证照，请单独拍摄或切换页面。"]
    values = {k: next(iter(v)) for k, v in observed.items() if len(v) == 1}
    notes = ["同一字段出现不同内容，请对照原件补填。"] if len(values) < len(observed) else []
    if values.get("from_date", "") > values.get("to_date", "9999-12-31"):
        del values["from_date"], values["to_date"]
        notes.append("起止日期顺序异常，请核对。")
    return values, notes
