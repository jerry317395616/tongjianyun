"""Read-only enterprise directory client. No dependency on login or attendance."""

from collections import deque
from time import monotonic, sleep
import re

import requests

TOKEN = "https://api.dingtalk.com/v1.0/oauth2/accessToken"
CONTACT = "https://oapi.dingtalk.com/topapi/v2/"
LIMITS = (500, 5000)
# DingTalk returns a separate home-school directory beside the internal departments.
HOME_SCHOOL_DIRECTORY = "-7"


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
    if not re.fullmatch(r"[1-9]\d{0,18}", str(value)):
        raise DirectoryError("钉钉返回了无效的内部部门编号，请核对授权部门范围。")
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
        if not isinstance(result, list):
            raise DirectoryError("钉钉子部门列表不完整，请稍后重试。")
        children = []
        for child in result:
            if not isinstance(child, dict) or str(child.get("parent_id", dept)) != dept:
                raise DirectoryError("钉钉子部门与上级部门不一致，请核对组织架构后重试。")
            # This virtual root entry is not valid for department/listsub or user/list.
            if dept == "1" and str(child.get("dept_id")) == HOME_SCHOOL_DIRECTORY:
                continue
            children.append((_dept_id(child.get("dept_id")), _text(child.get("name"))))
        return children

    def _page(self, dept, cursor, size):
        result = self._call("user/list", dept_id=int(dept), cursor=cursor, size=size)
        if not (
            isinstance(result, dict)
            and isinstance(result.get("list"), list)
            and isinstance(result.get("has_more"), bool)
        ):
            raise DirectoryError("钉钉人员列表或分页信息不完整，请稍后重试。")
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
            for child_id, child_name in self._children(dept):
                if child_id in seen:
                    raise DirectoryError("钉钉部门编号重复或层级循环，请核对组织架构后重试。")
                seen.add(child_id)
                if len(seen) > LIMITS[0]:
                    raise DirectoryError("超过单园 500 个部门，请缩小通讯录范围。")
                queue.append((child_id, child_name, dept, depth + 1))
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
                    if full_name != person["name"]:
                        raise DirectoryError("同一钉钉人员在不同部门的姓名不一致，请核对后重试。")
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
