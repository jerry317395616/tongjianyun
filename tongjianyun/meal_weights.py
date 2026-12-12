"""Record the procurement weight basis and verify it against the published recipes."""
# ruff: noqa: RUF001

from collections import defaultdict
from decimal import Decimal, InvalidOperation

import frappe
from frappe import _
from frappe.utils import getdate, now_datetime

from tongjianyun.business_admin import can_manage


def _number(value):
	try:
		number = Decimal(str(value or 0))
	except InvalidOperation, TypeError, ValueError:
		frappe.throw(_("食材数量无效。"))
	if not number.is_finite():
		frappe.throw(_("食材数量必须是有限数值。"))
	return number


def published_weight_basis(plans):
	"""Only approved standard recipes define qty as gross weight in the same UOM as net."""
	from tongjianyun.standard_recipes import MARKER, NET_QTY, PUBLISHED, STATE

	names = {row.bom_no for plan in plans for row in plan.po_items}
	if not names:
		return False
	for name in names:
		bom = frappe.get_doc("BOM", name)
		if not (bom.docstatus == 1 and bom.is_active and bom.get(MARKER)
		        and bom.get(STATE) == PUBLISHED and bom.items):
			return False
		if any(not row.uom or not 0 < _number(row.get(NET_QTY)) <= _number(row.qty)
		       for row in bom.items):
			return False
	return True


def weight_evidence(week, *, automatic=False):
	from tongjianyun.meal_planning import _digest, _json

	baseline = _json(week.population_snapshot).get("recipe_hashes", {})
	if len(week.meals) != 25 or len(baseline) != 25:
		frappe.throw(_("请先完整初始化本周25个餐次，再确认食谱重量口径。"))
	proof = {
		"version": 1,
		"week": week.name,
		"company": week.company,
		"basis": "采购毛重",
		"meaning": "清洗去皮前毛重；现有配方数量不再增加清洗去皮损耗",
		"source": "已发布标准配方毛重与可食净量" if automatic else "人工确认",
		"confirmed_by": "系统自动识别" if automatic else frappe.session.user,
		"confirmed_at": str(now_datetime()),
		"baseline_recipe_hashes": baseline,
	}
	proof["proof_hash"] = _digest(proof)
	return {"requirement_weight_basis": "采购毛重", "requirement_weight_snapshot": frappe.as_json(proof)}


@frappe.whitelist(methods=["POST"])
def confirm_requirement_weight_basis(week_name, basis="采购毛重", modified=None):
	from tongjianyun.meal_planning import _json, _week

	from tongjianyun.canteen_ops.menu_handoff import check_purchase_actor

	week = _week(week_name, lock=True)
	check_purchase_actor(week)
	if not {"System Manager", "Purchase Manager"}.intersection(frappe.get_roles()) and not can_manage(week.company):
		frappe.throw(_("需要采购负责人确认原食谱计量口径。"), frappe.PermissionError)
	if basis != "采购毛重":
		frappe.throw(_("本阶段仅接受已确认的清洗去皮前采购毛重；不自动推断净料率。"))
	if week.docstatus == 2 or week.get("kitchen_reconciled"):
		frappe.throw(_("已取消或已核销周不能重新确认计量口径。"))
	if modified and str(week.modified) != str(modified):
		frappe.throw(_("食谱已更新，请刷新后重新确认采购毛重。"))
	if _json(week.get("requirement_weight_snapshot")):
		verify_purchase_weight_basis(week)
		return {"name": week.name, "basis": basis, "already_confirmed": True}
	week.db_set(weight_evidence(week), update_modified=True)
	return {"name": week.name, "basis": basis, "already_confirmed": False}


def verify_purchase_weight_basis(week, material_requests=None):
	"""Validate a controlled gross-weight acknowledgement and native demand sources."""
	from tongjianyun.meal_adjustments import get_effective_meals
	from tongjianyun.meal_planning import _digest, _json, _recipe_signature, online_start
	from tongjianyun.meal_procurement import stored_plan_quantity

	if isinstance(week, str):
		week = frappe.get_doc("Meal Planning Week", week)
	week.check_permission("read")
	proof = _json(week.get("requirement_weight_snapshot"))
	claimed_hash = proof.get("proof_hash")
	content = {key: value for key, value in proof.items() if key != "proof_hash"}
	if (
		week.get("requirement_weight_basis") != "采购毛重"
		or proof.get("basis") != "采购毛重"
		or proof.get("week") != week.name
		or proof.get("company") != week.company
		or not proof.get("confirmed_by")
		or claimed_hash != _digest(content)
	):
		frappe.throw(_("请先由采购负责人确认原表采用清洗去皮前毛重。"))
	baseline = _json(week.population_snapshot).get("recipe_hashes", {})
	if proof.get("baseline_recipe_hashes") != baseline:
		frappe.throw(_("配方基线已变化，请重新核对采购计量口径。"))
	requests = [frappe.get_doc("Material Request", req) if isinstance(req, str) else req
	            for req in material_requests or ()]
	requested_plans = {line.production_plan for request in requests for line in request.items}
	start = online_start(week)
	for meal in get_effective_meals(week):
		if meal.get("service_suspended") or not meal.planned_headcount:
			continue
		if getdate(meal.meal_date) < start and meal.production_plan not in requested_plans:
			continue
		plan = frappe.get_doc("Production Plan", meal.production_plan)
		if _recipe_signature(plan) != meal.get("recipe_hash"):
			frappe.throw(_("当前菜品配方与已确认计量依据不一致。"))
	# Compare the source plan's frozen gross requirement, not purchase quantity:
	# purchase quantity legitimately excludes existing stock and committed supply.
	validated_plans = set()
	for request in requests:
		if request.company != week.company:
			frappe.throw(_("采购申请所属园所与计量确认不一致。"))
		for line in request.items:
			plan = frappe.get_doc("Production Plan", line.production_plan)
			if plan.get("custom_meal_week") != week.name:
				frappe.throw(_("采购申请包含不属于本周的生产计划。"))
			source = next((row for row in plan.mr_items if row.name == line.material_request_plan_item), None)
			if not source or source.item_code != line.item_code:
				frappe.throw(_("采购申请原料来源缺失。"))
			if plan.name in validated_plans:
				continue
			if plan.get("custom_meal_adjustment"):
				adjustment = frappe.get_doc("Meal Plan Adjustment", plan.custom_meal_adjustment)
				frozen = _json(adjustment.applied_snapshot).get("requirements", [])
				if adjustment.docstatus != 1 or adjustment.meal_week != week.name:
					frappe.throw(_("调整采购尚未完成审核。"))
			else:
				frozen = _json(week.procurement_snapshot).get("rows", [])
			expected, actual = defaultdict(Decimal), defaultdict(Decimal)
			for row in frozen:
				if row.get("production_plan") == plan.name:
					expected[(row["item_code"], row["warehouse"])] += stored_plan_quantity(row.get("required_qty"))
			for row in plan.mr_items:
				actual[(row.item_code, row.warehouse)] += _number(row.required_bom_qty)
			if not expected or dict(expected) != dict(actual):
				frappe.throw(_("原生生产计划食材数量与确认的毛重需求不一致。"))
			validated_plans.add(plan.name)
	return {"confirmed": True, "basis": "采购毛重", "proof_hash": claimed_hash}
