import json
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from tongjianyun.setup import module_dock as dock


class ModuleDockTests(TestCase):
    def test_refresh_only_site_defaults_once(self):
        rows = [
            dict(link_type="Sidebar", link_to="智慧食堂驾驶舱", title="自定标题", icon="chart-bar", hidden=1),
            dict(link_type="Sidebar", link_to="区域监管中心", icon="star"),
            dict(link_type="Workspace", link_to="区域监管中心", icon="chart-bar"),
            dict(link_type="Sidebar", link_to="膳食与食堂", icon="utensils"),
            dict(link_type="Sidebar", link_to="自建模块", icon="plug"),
        ]
        expected = [dict(row) for row in rows]
        expected[0]["icon"] = "gauge"
        expected[3]["icon"] = "chef-hat"

        def site(app):
            self.assertEqual(app, "tongjianyun")
            return SimpleNamespace(items=[Mock(as_dict=row.copy) for row in rows])

        with (
            patch.object(dock, "get_dock", side_effect=site),
            patch.object(dock, "save_site_dock") as save,
            patch.object(dock, "resolve_app_dock") as resolve,
        ):
            dock.sync_site_dock()
            save.assert_called_once_with("tongjianyun", expected)
            self.assertEqual(rows[0]["icon"], "chart-bar")
            rows[:] = expected
            dock.sync_site_dock("智慧食堂驾驶舱")
            save.assert_called_once()
            resolve.assert_not_called()

    def test_each_module_has_a_distinct_matching_header(self):
        self.assertEqual(len(set(dock.ICONS.values())), len(dock.ICONS))
        root = Path(__file__).resolve().parents[1]
        headers = {}
        for path in root.glob("tongjianyun_*/sidebar/*/*.json"):
            sidebar = json.loads(path.read_text(encoding="utf-8"))
            headers[sidebar["name"]] = sidebar["header_icon"]
        for shell, icon in dock.ICONS.items():
            if shell != "膳食与食堂":
                self.assertEqual(headers[shell], icon)
