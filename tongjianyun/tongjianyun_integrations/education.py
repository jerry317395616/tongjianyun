"""Read only DingTalk education APIs. Never include phone numbers, photos or union IDs."""

from collections import deque
import json
from time import monotonic, sleep

from . import dingtalk as dt

EDU = "https://oapi.dingtalk.com/topapi/edu/"


class SchoolClient(dt.Client):
    def check_school(self, title):
        # An internal department restriction cannot be translated into an education campus.
        if self.root != "1" or self._root() != title:
            raise dt.DirectoryError("请先核对全园钉钉连接。仅授权内部子部门时无法确定家校范围。")

    def _rows(self, path, **filters):
        field = "relations" if path == "user/relation/list" else "details"
        for page in range(1, 101):
            if monotonic() > self.deadline:
                raise dt.DirectoryError("家校通讯录读取超时，请缩小授权范围。")
            sleep(max(0, 0.11 - (monotonic() - self.last_call)))
            self.last_call = monotonic()
            result = dt._post(EDU + path, dict(filters, page_no=page, page_size=30), self.token)
            dt._valid(isinstance(result, dict) and isinstance(result.get("has_more"), bool))
            if "super_id" in filters and "super_id" in result:
                dt._valid(str(filters["super_id"]) == str(result["super_id"]))
            rows = result.get(field, [])
            dt._valid(isinstance(rows, list) and (rows or not result["has_more"]))
            for item in rows:
                dt._valid(isinstance(item, dict))
                if "class_id" in filters:
                    dt._valid(str(item.get("class_id", item.get("classId"))) == str(filters["class_id"]))
                yield item
            if not result["has_more"]:
                return
        raise dt.DirectoryError("家校名册分页过多，请核对班级范围。")

    def classes(self):
        queue = deque([({}, [], "")])
        seen, classes = set(), {}
        while queue:
            filters, path, grade = queue.popleft()
            for item in self._rows("dept/list", **filters):
                key = dt._dept_id(item.get("dept_id"))
                dt._valid(key not in seen and len(seen) < 500 and len(path) < 10)
                seen.add(key)
                name = dt._text(item.get("name"))
                kind = dt._text(item.get("dept_type"))
                if kind == "class":
                    classes[key] = dict(name=name, grade=grade, path=" / ".join(path))
                else:
                    queue.append((dict(super_id=int(key)), path + [name], name if kind == "grade" else grade))
        return classes

    def members(self, group, role):
        dt._valid(role in ("teacher", "student", "guardian"))
        members = {}
        for item in self._rows("user/list", class_id=int(group), role=role):
            uid = dt._text(item.get("userid"), 256)
            dt._valid(item.get("role") == role and uid not in members)
            person = members[uid] = dict(name=dt._text(item.get("name")))
            if role == "teacher":
                feature = item.get("feature") or {}
                if isinstance(feature, str):
                    try:
                        feature = json.loads(feature)
                    except ValueError:
                        feature = {}
                person["adviser"] = isinstance(feature, dict) and str(feature.get("is_adviser")).lower() in (
                    "true",
                    "1",
                )
        return members

    def families(self, group):
        parents = self.members(group, "guardian")
        links = {}
        for r in self._rows("user/relation/list", class_id=int(group)):
            parent = dt._text(r.get("from_userid"), 256)
            child = dt._text(r.get("to_userid"), 256)
            dt._valid(parent in parents and (parent, child) not in links)
            links[parent, child] = dict(
                name=parents[parent]["name"], relation=dt._text(r.get("relation_name"))
            )
        return links
