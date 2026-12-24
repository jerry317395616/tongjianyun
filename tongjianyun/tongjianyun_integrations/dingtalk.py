"""Read-only enterprise directory client. No dependency on login or attendance."""

from collections import deque
from time import monotonic, sleep
import re

import requests

TOKEN = "https://api.dingtalk.com/v1.0/oauth2/accessToken"
CONTACT = "https://oapi.dingtalk.com/topapi/v2/"
LIMITS = (500, 5000)


class DirectoryError(Exception):
    """Only fixed, user-facing messages may leave the transport layer."""


def _post(url, body, token=None):
    try:
        response = requests.post(
            url,
            params={"access_token": token} if token else None,
            json=body,
            timeout=(4, 10),
            allow_redirects=False,
        )
        if response.status_code == 429:
            raise DirectoryError("钉钉调用过于频繁，请稍后重试。")
        if not 200 <= response.status_code < 300:
            raise DirectoryError("钉钉拒绝请求，请核对应用凭据、权限和出口 IP 配置。")
        data = response.json()
    except (requests.RequestException, ValueError):
        raise DirectoryError("钉钉连接失败或响应异常，请检查网络后重试。") from None
    if not isinstance(data, dict):
        raise DirectoryError("钉钉响应格式异常。")
    if not token:
        value = data.get("accessToken")
        if not isinstance(value, str) or not value:
            raise DirectoryError("无法验证钉钉应用，请核对 AppKey 和 AppSecret。")
        return value
    if data.get("errcode") not in (0, "0"):
        code = str(data.get("errcode"))
        code = code if re.fullmatch(r"\d{1,9}", code) else "未知"
        raise DirectoryError(f"钉钉接口返回错误码 {code}，请核对通讯录权限、可见范围与部门编号。")
    return data.get("result")


def _valid(ok):
    if not ok:
        raise DirectoryError("钉钉通讯录返回不完整或数据冲突，已停止本次同步。")


def _dept_id(value):
    _valid(re.fullmatch(r"[1-9]\d{0,18}", str(value)))
    return str(value)


def _text(value, limit=140):
    _valid(isinstance(value, str) and 0 < len(value.strip()) <= limit)
    return value.strip()


class Client:
    def __init__(self, key, secret, root):
        self.deadline = monotonic() + 450
        self.root = _dept_id(root)
        self.token = _post(TOKEN, {"appKey": key, "appSecret": secret})
        self.last_call = 0

    def _call(self, path, **kwargs):
        if monotonic() > self.deadline:
            raise DirectoryError("通讯录拉取超时，请缩小应用可见范围后重试。")
        sleep(max(0, 0.10 - (monotonic() - self.last_call)))
        self.last_call = monotonic()
        return _post(CONTACT + path, kwargs, self.token)

    def _root(self):
        result = self._call("department/get", dept_id=int(self.root))
        _valid(isinstance(result, dict) and _dept_id(result.get("dept_id")) == self.root)
        return _text(result.get("name"))

    def _children(self, dept):
        result = self._call("department/listsub", dept_id=int(dept))
        _valid(isinstance(result, list))
        return result

    def _page(self, dept, cursor, size):
        result = self._call("user/list", dept_id=int(dept), cursor=cursor, size=size)
        _valid(isinstance(result, dict) and isinstance(result.get("list"), list))
        _valid(isinstance(result.get("has_more"), bool))
        return result

    def verify(self):
        name = self._root()
        self._children(self.root)
        self._page(self.root, 0, 1)
        return name

    def fetch(self, expected_root):
        root_name = self._root()
        if root_name != expected_root:
            raise DirectoryError("授权根部门名称已变化，请重新验证应用后再同步。")
        queue = deque([(self.root, root_name, "", 0)])
        seen, departments, people = {self.root}, [], {}
        while queue:
            dept, name, parent, depth = queue.popleft()
            for child in self._children(dept):
                _valid(isinstance(child, dict))
                child_id = _dept_id(child.get("dept_id"))
                _valid(child_id not in seen and str(child.get("parent_id", dept)) == dept)
                seen.add(child_id)
                if len(seen) > LIMITS[0]:
                    raise DirectoryError("超过单园 500 个部门，请缩小通讯录范围。")
                queue.append((child_id, _text(child.get("name")), dept, depth + 1))
            members, cursors, cursor = set(), set(), 0
            while True:
                _valid(cursor not in cursors)
                cursors.add(cursor)
                page = self._page(dept, cursor, 100)
                for row in page["list"]:
                    _valid(isinstance(row, dict))
                    uid = _text(row.get("userid"), 256)
                    full_name = _text(row.get("name"))
                    person = people.setdefault(
                        uid,
                        dict(
                            name=full_name,
                            title=str(row.get("title") or "")[:80],
                            mobile=str(row.get("mobile") or ""),
                            departments=[],
                        ),
                    )
                    _valid(full_name == person["name"])
                    if uid not in members:
                        members.add(uid)
                        person["departments"].append(dept)
                    if len(people) > LIMITS[1]:
                        raise DirectoryError("超过单园 5000 名人员，请缩小通讯录范围。")
                if not page["has_more"]:
                    break
                value = page.get("next_cursor")
                _valid(page["list"] and re.fullmatch(r"\d{1,19}", str(value)))
                cursor = int(value)
            departments.append(dict(id=dept, name=name, parent=parent, depth=depth, count=len(members)))
        return departments, people
