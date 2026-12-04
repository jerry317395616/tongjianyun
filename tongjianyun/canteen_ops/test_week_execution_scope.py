"""Regression tests for a midweek start, historical confirmation and archive evidence."""
import json
from datetime import date
from unittest import TestCase
from unittest.mock import Mock, patch

import frappe

from tongjianyun.canteen_ops import week_execution_scope as scope


MON = date(2026, 11, 30)
TUE = date(2026, 12, 1)
WED = date(2026, 12, 2)


class WeekExecutionScopeTests(TestCase):
    def setUp(self):
        self.week = frappe._dict(name="SERVICE", company="K", canteen="C", week_start=MON,
                                 service_mode="自主经营", workflow_state="供餐执行中", docstatus=0,
                                 has_permission=Mock(return_value=True))
        self.file = frappe._dict(name="F", attached_to_name="SERVICE", attached_to_doctype=scope.SERVICE,
                                 content_hash="original", is_folder=0, get_doc_before_save=Mock(return_value=None))
        self.served = {"date": str(TUE), "status": "已供餐", "reason": "据现场供餐表核实",
                       "source_service": "SERVICE", "file": "F", "content_hash": "original"}
        self.stopped = {"date": str(MON), "status": "未供餐", "reason": "现场停供已核实"}
        self.entry = frappe._dict(name="SERVICE", start_date=WED, modified="v2", history_json=json.dumps(
            {str(TUE): self.served, str(MON): self.stopped}))

    def replacing(self, owner, key, **args):
        patcher = patch.object(owner, key, **args)
        self.addCleanup(patcher.stop)
        return patcher.start()

    def test_start_defaults_to_monday_and_suggestion_preserves_earliest_existing_work(self):
        self.replacing(scope, "_stored", return_value=None)
        self.assertEqual(scope.execution_start(self.week), MON)
        self.replacing(scope, "getdate", side_effect=lambda value=None: value or date(2026, 12, 3))
        self.assertEqual(scope._latest(self.week, {MON, WED, date(2026, 12, 4)}, {WED}), WED)
        self.assertFalse(scope.historical_pending(self.week, {MON, TUE, WED}))

    def test_standalone_empty_week_can_start_today_until_there_is_earlier_work(self):
        from tongjianyun.canteen_ops import menu_workflow

        menu = frappe._dict(name="MENU", company="K", custom_tjy_canteen="C", week_start=MON, docstatus=0)
        self.replacing(scope, "getdate", side_effect=lambda value=None: value or WED)
        self.replacing(menu_workflow, "enabled", return_value=False)
        self.replacing(scope, "service_for_menu", return_value=None)
        self.replacing(frappe.db, "get_value", return_value="自主经营")
        available_plan = self.replacing(frappe.db, "exists", return_value=None)
        previous = self.replacing(scope, "_online_days", return_value=(set(), set(), set()))
        self.assertEqual(scope.standalone_draft_start(menu, {TUE, WED}), WED)
        previous.return_value = ({TUE}, set(), set())
        self.assertIsNone(scope.standalone_draft_start(menu, {TUE, WED}))
        previous.return_value = (set(), set(), set())
        available_plan.return_value = "P1"
        self.assertIsNone(scope.standalone_draft_start(menu, {TUE, WED}))

    def test_saved_standalone_start_keeps_earlier_dates_for_historical_verification(self):
        from tongjianyun.canteen_ops.service_calendar import online_dates

        menu = frappe._dict(week_start=MON, population_snapshot=json.dumps({scope.STANDALONE_START: str(WED)}))
        self.replacing(scope, "service_for_menu", return_value=None)
        record = self.replacing(scope, "_stored", return_value=None)
        dates = {TUE, WED}
        self.assertEqual(scope.execution_start_for_menu(menu), WED)
        self.assertEqual(online_dates(menu, dates, service=self.week), {WED})
        self.assertEqual(scope.historical_pending(self.week, dates, week=menu), {TUE})
        record.return_value = frappe._dict(start_date=TUE)
        self.assertEqual(online_dates(menu, dates, service=self.week), dates)

    def test_new_menu_can_use_a_term_starting_midweek_without_selecting_an_ambiguous_term(self):
        from tongjianyun.canteen_ops import menu_workflow as workflow

        self.replacing(workflow, "enabled", return_value=True)
        self.replacing(scope, "service_for_menu", return_value=None)
        self.replacing(workflow.c, "roles", return_value={"膳食业务经办员"})
        self.replacing(frappe, "has_permission", return_value=True)
        self.replacing(workflow, "_menu_scope", return_value=("C", MON))
        terms = [("PREVIOUS", date(2026, 10, 1), date(2026, 11, 29)),
                 ("FIRST-WEEK", WED, date(2027, 1, 30)),
                 ("NEXT", date(2026, 12, 7), date(2027, 1, 30))]

        def find_terms(doctype, filters, **options):
            self.assertEqual((doctype, filters["company"], filters["canteen"], filters["docstatus"]),
                             (workflow.c.TERM, "K", "C", 1))
            return [name for name, start, end in terms
                    if start <= filters["from_date"][1] and end >= filters["to_date"][1]]

        self.replacing(frappe, "get_list", side_effect=find_terms)
        menu = frappe._dict(company="K")
        self.assertEqual(workflow._start_context(menu), (None, ("C", "FIRST-WEEK")))
        terms.append(("SECOND-MATCH", MON, WED))
        self.assertEqual(workflow._start_context(menu), (None, None))

    def test_only_supported_prestart_dates_are_resolved(self):
        self.replacing(scope, "_stored", return_value=self.entry)
        self.replacing(scope, "_menu", return_value="W")
        activity = set()
        closed = set()
        kitchen = set()
        self.replacing(scope, "_online_days", return_value=(activity, closed, kitchen))
        files = [self.file]
        self.replacing(scope, "_proof_files", return_value=files)

        def pending():
            return scope.historical_pending(self.week, {MON, TUE, WED})

        self.assertEqual(pending(), set())
        self.file.content_hash = "replaced"
        self.assertEqual(pending(), {TUE})
        self.file.content_hash = "original"
        self.file.attached_to_name = "another-week"
        self.assertEqual(pending(), {TUE})
        self.file.attached_to_name = self.week.name
        files.clear()
        self.assertEqual(pending(), {TUE})
        files.append(self.file)
        activity.update({MON, TUE})
        # A real recorded meal contradicts a no-service statement.
        self.assertEqual(pending(), {MON})
        kitchen.add(TUE)
        self.assertEqual(pending(), {MON, TUE})
        closed.add(TUE)
        self.assertEqual(pending(), {MON})

    def test_suspended_online_meals_can_have_a_verified_empty_freeze_without_closing_history(self):
        from tongjianyun import meal_adjustments, meal_planning, meal_stock_claims as claims
        from tongjianyun.canteen_ops import service_calendar as calendar

        meals = [frappe._dict(meal_date=MON, meal_type="早餐", service_suspended=0)]
        meals.extend(frappe._dict(meal_date=WED, meal_type=slot, service_suspended=1, suspension_reason="放假")
                     for slot in meal_planning.SLOTS)
        week = frappe._dict(company="K", week_start=MON, week_end=date(2026, 12, 4), meals=meals, docstatus=1)
        proof = dict(version=2, company="K", week_start=str(MON), week_end=str(week.week_end), rows=[], bom_sources=[])
        proof["basis_hash"] = claims._hash(proof)
        week.procurement_snapshot = proof
        self.replacing(scope, "execution_start_for_menu", return_value=WED)
        self.replacing(calendar, "scheduled_dates", return_value={MON, WED})
        self.replacing(meal_adjustments, "get_effective_meals", return_value=meals)
        self.assertEqual(calendar.confirmed_suspension_dates(week), {WED})
        self.assertEqual(claims._frozen_rows(week), ([], 2))
        meals[-1].suspension_reason = ""
        self.assertFalse(calendar.confirmed_suspension_dates(week))
        meals[-1].service_suspended = 0
        with self.assertRaises(frappe.ValidationError):
            claims._frozen_rows(week)
        meals[-1].service_suspended = 1
        proof["basis_hash"] = "invalid"
        with self.assertRaises(frappe.ValidationError):
            claims._frozen_rows(week)

    def test_weight_verification_retains_requested_historical_plan_while_scoping_new_procurement(self):
        from types import SimpleNamespace
        from tongjianyun import meal_adjustments, meal_planning, meal_weights

        week = frappe._dict(name="W", company="K", requirement_weight_basis="采购毛重", check_permission=Mock())
        baseline = {"P-MON": "old", "P-WED": "new"}
        proof = dict(week="W", company="K", confirmed_by="reviewer", basis="采购毛重", baseline_recipe_hashes=baseline)
        proof["proof_hash"] = meal_planning._digest(proof)
        week.requirement_weight_snapshot = proof
        week.population_snapshot = {"recipe_hashes": baseline}
        self.replacing(scope, "execution_start_for_menu", return_value=WED)
        self.replacing(meal_adjustments, "get_effective_meals", return_value=[
            frappe._dict(meal_date=day, planned_headcount=12, production_plan=name, recipe_hash=baseline[name])
            for day, name in ((MON, "P-MON"), (WED, "P-WED"))])
        self.replacing(frappe, "get_doc", side_effect=lambda dt, name: name)
        signature = self.replacing(meal_planning, "_recipe_signature", side_effect=lambda plan: "new")
        self.assertTrue(meal_weights.verify_purchase_weight_basis(week)["confirmed"])
        signature.assert_called_once_with("P-WED")
        with self.assertRaises(frappe.ValidationError):
            meal_weights.verify_purchase_weight_basis(week, [SimpleNamespace(items=[frappe._dict(production_plan="P-MON")])])

    def test_competing_confirmation_reloads_scope_under_lock_before_any_write(self):
        editable = self.replacing(scope, "_editable", return_value=(self.week, "W"))
        lookup = self.replacing(scope, "_stored", return_value=self.entry)
        write = self.replacing(scope, "_write")
        with self.assertRaises(frappe.ValidationError):
            scope.confirm_history(self.week.name, str(MON), "未供餐", "现场已核实", "stale")
        editable.assert_called_once_with(self.week.name, history=True)
        lookup.assert_called_once_with(self.week, lock=True)
        write.assert_not_called()

    def test_submission_checks_live_attachment_owner_and_permissions(self):
        self.replacing(scope, "_editable", return_value=(self.week, "W"))
        self.replacing(scope, "_stored", return_value=self.entry)
        self.replacing(scope, "_dates", return_value={MON, TUE, WED})
        self.replacing(scope, "_online_days", return_value=(set(), set(), set()))
        self.replacing(scope, "get_scope")
        write = self.replacing(scope, "_write")
        lookup = self.replacing(frappe.db, "get_value", return_value=None)
        with self.assertRaises(frappe.ValidationError):
            scope.confirm_history(self.week.name, str(TUE), "已供餐", "按送餐记录核实", "v2", file="F")
        lookup.assert_called_with("File", {"name": "F", "attached_to_doctype": scope.SERVICE,
                                "attached_to_name": self.week.name, "is_folder": 0}, "content_hash", for_update=True)
        write.assert_not_called()
        lookup.return_value = self.file.content_hash
        attachment = self.replacing(frappe, "get_doc").return_value
        attachment.check_permission.side_effect = frappe.PermissionError
        with self.assertRaises(frappe.PermissionError):
            scope.confirm_history(self.week.name, str(TUE), "已供餐", "按送餐记录核实", "v2", file="F")
        write.assert_not_called()
        attachment.check_permission.side_effect = None
        scope.confirm_history(self.week.name, str(TUE), "已供餐", "按送餐记录核实", "v2", file="F")
        saved = write.call_args.args[2][str(TUE)]
        self.assertEqual((saved["file"], saved["content_hash"], saved["source_service"]), ("F", "original", "SERVICE"))
        self.assertTrue(saved["reviewed_by"] and saved["reviewed_at"])

    def test_history_can_be_resolved_after_kitchen_close_but_freezes_at_archive_review(self):
        roles = self.replacing(scope.c, "roles", return_value={"膳食业务经办员"})
        self.week.workflow_state = "待全部办结"
        self.assertTrue(scope._can_edit(self.week, history=True))
        self.assertFalse(scope._can_edit(self.week))
        roles.return_value = {"Stock Manager"}
        self.assertFalse(scope._can_edit(self.week, history=True))
        roles.return_value = {"膳食业务经办员"}
        for state in ("待归档复核", "已归档"):
            self.week.workflow_state = state
            self.assertFalse(scope._can_edit(self.week, history=True))

    def test_changed_proof_flags_only_signed_weeks_using_that_file(self):
        unused = frappe._dict(name="other", history_json="{}")
        self.replacing(frappe.db, "exists", return_value=True)
        self.replacing(frappe.db, "get_value", return_value=frappe._dict(company="K", canteen="C", week_start=MON))
        company_lock = self.replacing(scope.c, "lock_company")
        self.replacing(scope.c, "locked_rows", return_value=[frappe._dict(name="archive"), frappe._dict(name="other")])
        self.replacing(scope, "_stored", side_effect=lambda row, lock: self.entry if row.name == "archive" else unused)
        flagged = self.replacing(frappe.db, "set_value")
        scope.flag_changed_file(self.file, "after_delete")
        company_lock.assert_called_once_with("K")
        flagged.assert_called_once_with(scope.SERVICE, "archive", "archive_recheck", 1, update_modified=False)
        flagged.reset_mock()
        self.file.get_doc_before_save.return_value = frappe._dict(self.file)
        scope.flag_changed_file(self.file, "on_update")
        flagged.assert_not_called()
        self.file.content_hash = "replaced"
        scope.flag_changed_file(self.file, "on_update")
        flagged.assert_called_once()
