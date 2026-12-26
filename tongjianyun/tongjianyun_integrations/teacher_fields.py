"""Optional, read-only onboarding hints. No directory or personnel data is persisted here."""

import json
import re
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from time import monotonic, sleep

from . import dingtalk as dt

_HR = "https://oapi.dingtalk.com/topapi/smartwork/hrm/employee/"
_CODES = {
    "sys02-sexType": "gender",
    "sys02-birthTime": "birth",
    "sys00-confirmJoinTime": "joined",
    "sys00-email": "email",
}
_CHINA = timezone(timedelta(hours=8))


def _status(exc):
    # The shared transport strips provider messages and only exposes numeric error codes.
    if re.search(r"错误码 (?:60011|50002|400020)\b", str(exc)):
        return "denied"
    return "error"


def _day(value):
    text = str(value).strip()
    try:
        if re.fullmatch(r"\d{12,13}", text):
            day = datetime.fromtimestamp(int(text) / 1000, _CHINA).date()
        else:
            day = date.fromisoformat(text)
        if date(1900, 1, 1) < day <= datetime.now(_CHINA).date():
            return day.isoformat()
    except (ValueError, OSError, OverflowError):
        pass


def _email(value):
    if isinstance(value, str):
        text = value.strip()
        if len(text) <= 140 and re.fullmatch(
            r"[^@\s*<>;,]+@[^@\s*<>;,]+\.[^@\s*<>;,]+", text
        ):
            return text.lower()


def _fields(row):
    fields = row.get("field_data_list", row.get("field_list", []))
    dt._valid(isinstance(fields, list))
    result = {}
    for field in fields:
        dt._valid(isinstance(field, dict))
        key = _CODES.get(str(field.get("field_code")).removeprefix("hrm-"))
        if not key:
            continue
        data = field.get("field_value_list", [field])
        if not data:
            continue
        dt._valid(
            isinstance(data, list) and len(data) == 1 and isinstance(data[0], dict)
        )
        value, label = data[0].get("value"), data[0].get("label")
        if key == "gender":
            # Enum keys vary. Require a textual label rather than guessing a numeric code.
            candidate = {
                "男": "Male",
                "女": "Female",
                "male": "Male",
                "female": "Female",
            }.get(str(label or value).strip().lower())
        elif key == "email":
            candidate = _email(value) or _email(label)
        else:
            candidate = _day(value) or _day(label)
        if candidate:
            dt._valid(result.get(key, candidate) == candidate)
            result[key] = candidate
    return result


def _roster(client, ids, agent_id):
    # The v2 endpoint requires an agent ID. Internal apps can use the older endpoint
    # without it. Never retry a rejected request against a different endpoint.
    if agent_id:
        dt._valid(re.fullmatch(r"[1-9]\d{0,18}", str(agent_id)))
        path = "v2/list"
        body = dict(
            agentid=int(agent_id),
            userid_list=",".join(ids),
            field_filter_list=",".join(_CODES),
        )
    else:
        path = "list"
        body = dict(
            userid_list=json.dumps(ids, separators=(",", ":")),
            field_filter_list=json.dumps(
                ["hrm-" + code for code in _CODES], separators=(",", ":")
            ),
        )
    sleep(max(0, 0.11 - (monotonic() - client.last_call)))
    client.last_call = monotonic()
    rows = dt._post(_HR + path, body, client.token)
    dt._valid(isinstance(rows, list))
    result = {}
    for row in rows:
        dt._valid(isinstance(row, dict))
        uid = row.get("userid")
        dt._valid(uid in ids and uid not in result)
        result[uid] = _fields(row)
    return result


def _contacts(client, ids, departments, deadline):
    if not departments and len(ids) == 1:
        row = client._call("user/get", userid=ids[0])
        dt._valid(isinstance(row, dict) and row.get("userid") == ids[0])
        yield row
        return
    # Only visit departments from the selected school's snapshot. A person in
    # multiple departments only needs one match and never yields more than once.
    groups = defaultdict(set)
    for uid in ids:
        for dept in departments.get(uid, []):
            groups[dt._dept_id(dept)].add(uid)
    pending, budget = set(ids), 12
    for dept, wanted in sorted(groups.items(), key=lambda item: -len(item[1])):
        cursor, seen = 0, set()
        while pending & wanted:
            dt._valid(monotonic() < deadline and budget and cursor not in seen)
            seen.add(cursor)
            budget -= 1
            page = client._page(dept, cursor, 100)
            for person in page["list"]:
                dt._valid(isinstance(person, dict))
                uid = person.get("userid")
                if isinstance(uid, str) and uid in wanted and uid in pending:
                    pending.remove(uid)
                    yield person
            if not page["has_more"]:
                break
            next_cursor = str(page.get("next_cursor"))
            dt._valid(re.fullmatch(r"\d{1,19}", next_cursor))
            cursor = int(next_cursor)
    dt._valid(not pending)


def read_fields(client, userids, agent_id=None, departments=None, names=None):
    """Read up to 50 pre-authorized directory IDs. Inputs must come from the server snapshot."""
    dt._valid(isinstance(userids, (list, tuple)))
    ids = list(userids)
    dt._valid(len(ids) <= 50)
    for uid in ids:
        dt._valid(isinstance(uid, str) and re.fullmatch(r"[^,\s\x00-\x1f]{1,256}", uid))
    dt._valid(len(ids) == len(set(ids)))
    result = dict(values={}, roster="unavailable", directory="unavailable")
    if not ids:
        return result

    deadline = min(client.deadline, monotonic() + 8)
    values = result["values"]
    if departments or len(ids) == 1:
        try:
            for row in _contacts(client, ids, departments, deadline):
                uid = row["userid"]
                if names is not None and dt._text(row.get("name")) != names.get(uid):
                    continue
                contact = {}
                if email := _email(row.get("org_email")) or _email(row.get("email")):
                    contact["email"] = email
                if joined := _day(row.get("hired_date")):
                    contact["joined"] = joined
                values[uid] = contact
            result["directory"] = "ok" if len(values) == len(ids) else "error"
        except dt.DirectoryError as exc:
            result["directory"] = _status(exc)

    # Only use directory-verified IDs when an identity snapshot is supplied.
    eligible = (
        list(values) if names is not None or departments or len(ids) == 1 else ids
    )
    if eligible:
        try:
            dt._valid(monotonic() < deadline)
            records = _roster(client, eligible, agent_id)
            for uid, data in records.items():
                contact = values.setdefault(uid, {})
                for key, value in data.items():
                    if key == "joined" and contact.get(key, value) != value:
                        # Conflicting hire dates require manual confirmation.
                        del contact[key]
                    else:
                        contact.setdefault(key, value)
            result["roster"] = "ok" if records else "unavailable"
        except dt.DirectoryError as exc:
            result["roster"] = _status(exc)
    result["values"] = {uid: fields for uid, fields in values.items() if fields}
    return result
