"""Public app assets, separate from authenticated school data and device queues."""

import json
from functools import lru_cache
from io import BytesIO
from pathlib import Path
from urllib.parse import urlencode

import frappe
from werkzeug.wrappers import Response

from tongjianyun.canteen_ops.common import permission
from tongjianyun.tongjianyun_mobile.access import schools, scoped_user

no_cache = 1
sitemap = 0
BUILD = "20261228.credential1"
ASSET = "/api/method/tongjianyun.tongjianyun_mobile.web.asset"
JS = (
    "mobile_queue.js",
    "workspace.js",
    "scanner.js",
    "planning.js",
    "office.js",
    "tools.js",
    "assistant.js",
    "credential.js",
    "mobile_work.js",
)
CSS = ("mobile_work.css", "workbench.css")
TERMINAL = ("camera.js", "terminal.js", "terminal.css")


def url(name):
    return ASSET + "?" + urlencode({"file": name, "v": BUILD})


def get_context(context):
    if frappe.session.user == "Guest":
        params = {
            key: frappe.form_dict.get(key, "")[:140]
            for key in ("tab", "company", "canteen", "day", "open", "task")
            if isinstance(frappe.form_dict.get(key), str)
        }
        route = "/mobile_work" + ("?" + urlencode(params) if params else "")
        frappe.local.flags.redirect_location = "/login?" + urlencode(
            {"redirect-to": route}
        )
        raise frappe.Redirect(302)
    permission(bool(schools()), "请使用已获授权的学校或区域监管账号。")
    context.update(
        dict(
            title="移动工作台",
            no_cache=1,
            show_sidebar=False,
            mobile_user=scoped_user(),
            scripts_mobile=["/assets/tongjianyun/js/credential_scan.js?v=" + BUILD, *map(url, JS)],
            styles_mobile=[*map(url, CSS), "/assets/tongjianyun/css/credential_scan.css?v=" + BUILD],
            worker_mobile=url("worker.js"),
            manifest_mobile=url("manifest.webmanifest"),
            touch_mobile=url("icon-192.png"),
        )
    )


@lru_cache(maxsize=2)
def _icon(size):
    from PIL import Image, ImageDraw

    # Monochrome chef's hat and tray on a maskable tile.
    tile = Image.new("RGB", (1024, 1024), "#0b7552")
    pen = ImageDraw.Draw(tile)
    for center, radius, y in [(352, 120, 422), (512, 155, 354), (672, 120, 422)]:
        pen.ellipse(
            (center - radius, y - radius, center + radius, y + radius), fill="#ffffff"
        )
    pen.rounded_rectangle((325, 408, 699, 604), 42, fill="#ffffff")
    pen.chord((229, 484, 795, 817), 0, 180, fill="#ffce72")
    output = BytesIO()
    tile.resize((size, size), Image.Resampling.LANCZOS).save(output, format="PNG")
    return output.getvalue()


def manifest():
    return dict(
        name="童健云移动工作台",
        short_name="移动工作台",
        id="/mobile_work",
        lang="zh-CN",
        start_url="/mobile_work",
        scope="/mobile_work",
        display="standalone",
        background_color="#f4f7f6",
        theme_color="#0b7552",
        icons=[
            dict(
                src=url(f"icon-{size}.png"),
                sizes=f"{size}x{size}",
                type="image/png",
                purpose="any maskable",
            )
            for size in (192, 512)
        ],
        shortcuts=[
            dict(name=label, url=f"/mobile_work?tab={tab}")
            for tab, label in (
                ("tasks", "我的待办"),
                ("scan", "扫一扫"),
                ("apps", "应用"),
            )
        ],
    )


@frappe.whitelist(allow_guest=True, methods=["GET"])
def asset(file, v=""):
    """Serve just the packaged allowlist. No user or school content in these responses."""
    headers = {
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": "public, max-age=86400" if v == BUILD else "no-cache",
    }
    if file in JS + CSS + TERMINAL:
        body = Path(__file__).with_name(file).read_bytes()
        mime = "text/css" if file.endswith(".css") else "application/javascript"
    elif file == "worker.js":
        headers.update(
            {"Service-Worker-Allowed": "/mobile_work", "Cache-Control": "no-cache"}
        )
        body = (
            Path(__file__)
            .with_name("worker.js")
            .read_text(encoding="utf-8")
            .replace(
                "__MW_ASSETS__",
                json.dumps(
                    [
                        url(name)
                        for name in (
                            *JS,
                            *CSS,
                            "icon-192.png",
                            "icon-512.png",
                            "manifest.webmanifest",
                        )
                    ]
                ),
            )
            .replace("__MW_BUILD__", BUILD)
        )
        mime = "application/javascript"
    elif file == "manifest.webmanifest":
        body = json.dumps(manifest(), ensure_ascii=False)
        mime = "application/manifest+json"
    elif file in ("icon-192.png", "icon-512.png"):
        body = _icon(192 if file == "icon-192.png" else 512)
        mime = "image/png"
    else:
        return Response(status=404)
    return Response(body, mimetype=mime, headers=headers)
