"""Family projections must contain only released menu data."""
from datetime import date
from unittest.mock import patch

import frappe
import pytest

from tongjianyun.canteen_ops import family_menu as family
from tongjianyun.canteen_ops import publication_board as board
from tongjianyun.canteen_ops import publication_data as data


def test_only_local_public_dish_images():
    for value in ("/files/番茄鸡蛋.png", "/assets/tongjianyun/images/dish-recipe-bowl.webp"):
        assert data.safe_image(value) == value
    for value in ("/private/files/dish.jpg", "/files/../private/doc.jpeg", "https://third.party/a.png",
                  "/files/a.svg", "//example.com/files/a.jpg", None):
        assert not data.safe_image(value)


def test_no_allergen_declaration_inferred_from_menu_title():
    assert data.ingredient_hints("鸡蛋（鲜）") == {"鸡蛋"}
    assert data.ingredient_hints("水果") == set()
    assert data.ingredient_hints(None) == set()


def test_history_only_displays_public_meal_changes():
    a = dict(date="2026-12-14", slot="早餐", menu="粥", cost=50)
    b = dict(a, slot="午点", menu="苹果")
    changed = data.changes([a, b], [dict(a, cost=55), dict(b, stopped=True)])
    assert changed == [dict(day=b["date"], slot=b["slot"], before="苹果", after="本餐停供")]
    assert data.changes([a], [dict(a, menu="小米粥")])[0]["after"] == "小米粥"


def test_preview_digest_invalidates_stale_publication():
    week = frappe._dict(meal_week="week", week_start="2026-12-14")
    token = board._digest(week, [{"menu": "粥"}], {})
    assert board._digest(week, [{"menu": "饭"}], {}) != token
    assert board._digest(week, [{"menu": "粥"}], {"daily": {"x": 1}}) != token


def test_fixed_channel_uses_only_opted_in_dates_and_the_exact_canteen():
    key = "A" * 48
    row = frappe._dict(canteen="canteen", company="school", access_mode="仅本周", url_key=key)
    def read(dt, filters, *args, **kwargs):
        if dt == data.CHANNEL:
            return row
        assert filters["canteen"] == "canteen" and filters["company"] == "school" and filters["docstatus"] == 1
        return "next" if filters["week_start"] == date(2026, 12, 21) else None
    with (patch.object(frappe.db, "get_value", side_effect=read),
          patch.object(frappe.db, "exists", return_value=True),
          patch.object(data, "today", return_value="2026-12-20")):
        assert data.resolve_channel(key) is None
        row.access_mode = "本周优先，可预告下周"
        assert data.resolve_channel(key) == "next"
        assert data.resolve_channel(key.lower()) is None
        row.access_mode = "关闭"
        assert data.resolve_channel(key) is None


def test_withdrawn_or_mismatched_week_token_does_not_open_menu():
    key = "a" * 43
    doc = frappe._dict(docstatus=2, public_key=key)
    with (patch.object(frappe.db, "get_value", return_value="pub"),
          patch.object(frappe, "get_doc", return_value=doc)):
        assert family.public_view(key) is None
        doc.docstatus = 1
        assert family.public_view(key.upper()) is None
        assert family.public_view("invalid") is None


def test_guest_projection_omits_source_ids_and_internal_notes():
    doc = frappe._dict(name="private-id", company="园所", week_start="2026-12-14", public_key="private-key",
                       public_revision=3, operator_name="食堂", origins="本园", additives="公开说明", public_menu="[]")
    with (patch.object(family, "_find_publication", return_value=doc),
          patch.object(data, "get_edition", return_value=frappe._dict(views=30, withdrawal="内部备注"))):
        result = family.public_view("example")
        assert result["revision"] == 3
        assert not any(k in result for k in ("views", "name", "owner", "key", "public_key", "withdrawal"))
        assert "private" not in str(result)


def test_input_never_assigns_internal_fields():
    with pytest.raises(frappe.ValidationError):
        board._info({"public_key": "supplied-by-client"})
    frappe.clear_messages()


def test_readonly_manager_cannot_persist_a_virtual_publication():
    with (patch.object(frappe, "has_permission", return_value=False),
          patch.object(board, "_get") as load):
        with pytest.raises(frappe.PermissionError):
            board.save({}, "preview", meal_week="approved-week", publish=1)
        load.assert_not_called()
    frappe.clear_messages()
