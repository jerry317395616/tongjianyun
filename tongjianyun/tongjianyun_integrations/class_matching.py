"""School-year scoped proposals. Names never establish an identity on their own."""

from collections import Counter, defaultdict
from hashlib import sha256
import json
import re
import unicodedata


def digest(value):
    return sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()


def label(value, company):
    return value.removesuffix(" · " + company)


def normalized(name, grade=""):
    name = re.sub(r"[\s()（）·-]", "", unicodedata.normalize("NFKC", name))
    prefix = re.match(r"^(托|小|中|大)", grade)
    if prefix and re.fullmatch(r"[0-9一二三四五六七八九十]+班", name):
        name = prefix[1] + name
    m = re.fullmatch(r"(托|小|中|大)(?:班|年级)?([一二三四五六七八九十]|\d{1,2})班?", name)
    if m:
        return m[1] + str(int(m[2]) if m[2].isdigit() else "〇一二三四五六七八九十".index(m[2])) + "班"
    return name


def assignments(teachers, people):
    return {uid: t for uid, t in teachers.items() if uid in people and people[uid]["name"] == t["name"]}


def suggestions(links, people, active):
    result = defaultdict(set)
    for entry in links.values():
        if entry["target"] not in active:
            continue
        for uid in assignments(entry["teachers"], people):
            result[uid].add(entry["target"])
    return {uid: sorted(items) for uid, items in result.items()}


def class_rows(company, source, links, local, people):
    by_name = defaultdict(list)
    for k in local:
        by_name[normalized(label(k, company))].append(k)
    occupied = {v["target"] for v in links.values()}
    counts = Counter(normalized(c["name"], c["grade"]) for c in source.values())
    rows = []
    for key, c in source.items():
        old = links.get(key)
        code = normalized(c["name"], c["grade"])
        teachers = assignments(c["staff"], people)
        proposed = ""
        if old:
            if old["target"] not in local:
                status = "原班级不可用"
            else:
                proposed = old["target"]
                if old["name"] != c["name"] or old["path"] != c["path"]:
                    status = "名称或年级变更"
                elif old["teachers"] != teachers:
                    status = "任教变更"
                else:
                    status = "已关联"
        elif counts[code] != 1 or len(by_name[code]) > 1 or occupied.intersection(by_name[code]):
            status = "待核对"
        elif by_name[code]:
            proposed = by_name[code][0]
            status = "推荐关联"
        else:
            status = "待新增"
        rows.append(
            dict(
                key=key,
                name=c["name"],
                grade=c["grade"],
                path=c["path"],
                status=status,
                target=proposed,
                old=old and old["target"],
                before=old and old["name"],
                teachers=[dict(**t, matched=uid in teachers) for uid, t in c["staff"].items()],
                previous=[
                    t["name"] for uid, t in (old or {}).get("teachers", {}).items() if uid not in teachers
                ],
            )
        )
    for key, old in links.items():
        if key not in source:
            rows.append(
                dict(
                    key=key,
                    name=old["name"],
                    grade=old["grade"],
                    path=old["path"],
                    target="",
                    old=old["target"],
                    status="源端未返回",
                    missing=True,
                    teachers=[],
                    previous=[],
                )
            )
    return rows
