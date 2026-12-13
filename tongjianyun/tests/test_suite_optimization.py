from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as Row
from unittest import TestCase

from tongjianyun.canteen_ops.procurement_state import progress
from tongjianyun.canteen_ops.quote_channels import channel
from tongjianyun.canteen_ops.system_status import backup_status


class Request(dict):
    docstatus = 1
    status = "Pending"


class PurchasingProgressTests(TestCase):
    def test_approval_and_partial_order_do_not_finish_procurement(self):
        line = Row(stock_qty=10, ordered_qty=0, received_qty=0)
        self.assertEqual(progress(Request(), [line]), (False, "申请已审核，待下单"))
        line.ordered_qty = 4
        line.received_qty = 6
        self.assertEqual(progress(Request(), [line]), (False, "部分下单"))
        line.ordered_qty = 10
        self.assertEqual(progress(Request(), [line]), (True, "已全部下单"))

    def test_replaced_closed_and_invalid_lines_are_not_evidence(self):
        line = Row(stock_qty=1, ordered_qty=1, received_qty=1)
        self.assertFalse(progress(Request(custom_meal_superseded_by="other"), [line])[0])
        req = Request()
        req.status = "Stopped"
        self.assertFalse(progress(req, [line])[0])
        self.assertFalse(progress(Request(), [])[0])
        line.stock_qty = 0
        self.assertFalse(progress(Request(), [line])[0])

    def test_overordering_one_item_does_not_cover_another(self):
        lines = [Row(stock_qty=2, ordered_qty=4, received_qty=0), Row(stock_qty=2, ordered_qty=0, received_qty=0)]
        self.assertFalse(progress(Request(), lines)[0])
        lines[1].received_qty = 2
        self.assertTrue(progress(Request(), lines)[0])
        lines[0].ordered_qty = 0
        self.assertFalse(progress(Request(), lines)[0])

    def test_channels_do_not_equate_email_with_a_portal_or_an_offer(self):
        args = dict(portal=False, email=False, sent=False, enabled=False, answered=False)
        self.assertEqual(channel(**args), "缺少门户和邮箱")
        args.update(email=True)
        self.assertEqual(channel(**args), "未启用邮件邀请")
        args.update(enabled=True)
        self.assertEqual(channel(**args), "可发邮件邀请")
        args.update(sent=True)
        self.assertEqual(channel(**args), "已发邮件，待确认")
        args.update(portal=True)
        self.assertEqual(channel(**args), "门户可用")
        self.assertEqual(channel(**dict(args, answered=True)), "已报价")

    def test_local_backup_requires_recent_nonempty_database_file(self):
        with TemporaryDirectory() as root:
            folder = Path(root)
            path = folder / "test-database.sql.gz"
            path.touch()
            self.assertEqual(backup_status(folder, path.stat().st_mtime)[0], "待核对")
            path.write_bytes(b"test")
            now = path.stat().st_mtime
            self.assertEqual(backup_status(folder, now)[0], "已发现")
            self.assertEqual(backup_status(folder, now + 48 * 3600)[0], "待核对")
