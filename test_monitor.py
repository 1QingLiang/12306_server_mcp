import os
import tempfile
import unittest
from unittest.mock import patch

import httpx

from rail import QueryError, Rail
from test_query import fake

with patch.dict(os.environ, MCP_TOKEN="t" * 48):
    import service as s


class Monitor(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for name, value in [
            ("db", tmp.name + "/state.db"),
            ("rail", Rail(httpx.MockTransport(fake))),
            ("now", lambda: "2026-12-24 10:00"),
        ]:
            change = patch.object(s, name, value)
            change.start()
            self.addCleanup(change.stop)
        self.args = ("上海", "北京", "2026-12-25", "二等座")

    def test_run_pause_resume(self):
        task = s.create_task(*self.args)
        self.assertEqual(task["status"], "监控中")
        self.assertTrue(s.run_due())
        state = s.get_task(task["id"])
        self.assertEqual(state["latest"]["available"], 1)
        self.assertFalse(s.run_due())
        self.assertEqual(s.pause_task(task["id"])["status"], "已暂停")
        self.assertFalse(s.run_due())
        self.assertEqual(s.create_task(*self.args)["id"], task["id"])
        self.assertEqual(s.start_task(task["id"])["status"], "监控中")
        self.assertTrue(s.run_due())
        s.cancel_task(task["id"])
        with self.assertRaises(ValueError):
            s.start_task(task["id"])

    def test_no_stale_result(self):
        task = s.create_task(*self.args)

        def cancel(*args, **kwargs):
            s.cancel_task(task["id"])
            return {"available": 1}

        with patch.object(s.rail, "search", cancel):
            s.run_due()
        self.assertEqual(s.get_task(task["id"])["status"], "已取消")
        self.assertNotIn("latest", s.get_task(task["id"]))

    def test_failure(self):
        task = s.create_task(*self.args)
        with patch.object(s.rail, "search", side_effect=QueryError("暂不可用")):
            s.run_due()
        state = s.get_task(task["id"])
        self.assertIn("暂不可用", state["last_error"])
        self.assertFalse(s.run_due())

    def test_expiry(self):
        task = s.create_task(*self.args)
        with patch.object(s, "now", lambda: "2026-12-26 00:00"):
            self.assertFalse(s.run_due())
            self.assertEqual(s.get_task(task["id"])["status"], "已过期")

    def test_legacy(self):
        import sqlite3
        from contextlib import closing

        with closing(sqlite3.connect(s.db)) as conn:
            conn.execute(
                "CREATE TABLE tasks(id INTEGER PRIMARY KEY, origin TEXT,destination TEXT,date TEXT,start TEXT,end TEXT,seat TEXT,train TEXT,status TEXT)"
            )
            conn.execute(
                "INSERT INTO tasks VALUES(1,'上海','北京','2026-12-25','00:00','23:59','二等座','','等待接入')"
            )
            conn.commit()
        self.assertFalse(s.run_due())
        self.assertEqual(s.start_task(1)["status"], "监控中")
        self.assertTrue(s.run_due())

    def test_idle_server_resumes_without_client_requests(self):
        import time

        from starlette.testclient import TestClient

        task = s.create_task(*self.args)
        with TestClient(s.app):
            for _ in range(30):
                if s.get_task(task["id"]).get("latest"):
                    break
                time.sleep(0.05)
            self.assertEqual(s.get_task(task["id"])["latest"]["available"], 1)

    def test_budget_and_edit(self):
        t = s.create_task(*self.args, max_price=450)
        self.assertTrue(s.run_due())
        self.assertEqual(s.get_task(t["id"])["latest"]["available"], 0)
        updated = s.update_task(t["id"], max_price=500, train="g1")
        self.assertEqual(updated["train"], "G1")
        self.assertNotIn("latest", updated)
        self.assertTrue(s.run_due())
        self.assertEqual(s.get_task(t["id"])["latest"]["available"], 1)
        s.pause_task(t["id"])
        self.assertEqual(s.update_task(t["id"], max_price=0)["status"], "已暂停")
        self.assertFalse(s.run_due())

    def test_edit_conflict(self):
        a = s.create_task(*self.args)
        b = s.create_task(*self.args, max_price=500)
        self.assertNotEqual(a["id"], b["id"])
        with self.assertRaises(ValueError):
            s.update_task(a["id"], max_price=500)
        s.cancel_task(a["id"])
        with self.assertRaises(ValueError):
            s.update_task(a["id"], max_price=450)

    def test_wait_for_station_release(self):
        task = s.create_task("上海虹桥站", "北京", "2027-01-07", "二等座")
        with patch.object(s.rail, "search", wraps=s.rail.search) as query:
            self.assertTrue(s.run_due())
            query.assert_not_called()
            result = s.get_task(task["id"])
            self.assertEqual(result["next_check"], "2026-12-24 13:30")
            self.assertEqual(result["status"], "等待起售")
            with patch.object(s, "now", lambda: "2026-12-24 13:30"):
                self.assertTrue(s.run_due())
                query.assert_called_once()
                self.assertEqual(s.get_task(task["id"])["status"], "监控中")

    def test_station_without_suffix_waits_for_own_time(self):
        task = s.create_task("上海虹桥", "北京", "2027-01-07", "二等座")
        with patch.object(
            s.rail,
            "sales",
            return_value={
                "expected_release": "2026-12-24 13:30",
                "estimated_release_date": "2026-12-24",
                "stations": {"上海": "11:30", "上海虹桥": "13:30"},
            },
        ):
            self.assertTrue(s.run_due())
            self.assertEqual(s.get_task(task["id"])["next_check"], "2026-12-24 13:30")

    def test_auto_order_success(self):
        task = s.create_task(*self.args, auto_order=True, passengers="张三")
        self.assertEqual(task["auto_order"], 1)
        self.assertEqual(task["passengers"], "张三")
        calls = []

        class FakeFlow:
            def prepare(self, origin, destination, date, train, seat, passengers=None, max_price=0, seat_pref=""):
                calls.append(("prepare", train, seat, passengers))
                return {"confirm_token": "T1", "summary": {"unit_price": 553.0, "passengers": [{"name": "张三"}]}}

            def confirm(self, token):
                calls.append(("confirm", token))
                return {"state": "ordered", "order_id": "ED123", "summary": {}}

        with patch.object(s, "order_flow", FakeFlow()):
            self.assertTrue(s.run_due())
        state = s.get_task(task["id"])
        self.assertEqual(state["status"], "已下单")
        self.assertEqual(state["order_result"]["order_id"], "ED123")
        self.assertEqual(calls[0][0], "prepare")
        self.assertEqual(calls[1][0], "confirm")
        self.assertFalse(s.run_due())
        with self.assertRaises(ValueError):
            s.start_task(task["id"])

    def test_auto_order_failure_keeps_monitor(self):
        task = s.create_task(*self.args, auto_order=True)

        class BadFlow:
            def prepare(self, *a, **k):
                raise __import__("order").OrderError("当前无票")

            def confirm(self, token):
                raise AssertionError("should not confirm")

        with patch.object(s, "order_flow", BadFlow()):
            self.assertTrue(s.run_due())
        state = s.get_task(task["id"])
        self.assertEqual(state["status"], "监控中")
        self.assertEqual(state["order_result"]["state"], "failed")
        self.assertIn("当前无票", state["order_result"]["message"])

    def test_enable_auto_order_on_existing(self):
        task = s.create_task(*self.args)
        self.assertFalse(task.get("auto_order"))
        again = s.create_task(*self.args, auto_order=True, passengers="张三")
        self.assertEqual(again["id"], task["id"])
        self.assertEqual(again["auto_order"], 1)
        self.assertEqual(again["passengers"], "张三")
        off = s.update_task(task["id"], auto_order=False)
        self.assertEqual(off["auto_order"], 0)

    def test_auto_order_blocks_on_pending_order(self):
        task = s.create_task(*self.args, auto_order=True)

        class BlockedFlow:
            def prepare(self, *a, **k):
                raise __import__("order").OrderError("提交订单请求被拒绝：您还有未处理的订单")

        with patch.object(s, "order_flow", BlockedFlow()):
            self.assertTrue(s.run_due())
        state = s.get_task(task["id"])
        self.assertEqual(state["status"], "需处理订单")
        self.assertEqual(state["order_result"]["state"], "blocked")
        self.assertFalse(s.run_due())
        with self.assertRaises(ValueError):
            s.start_task(task["id"])

    def test_fallback_buys_other_seat(self):
        task = s.create_task(*self.args, auto_order=True, fallback=True)
        self.assertEqual(task["fallback"], 1)
        calls = []

        def search(raw, now, **kw):
            if raw["seat"] == "二等座":
                return {"trains": []}
            return {"trains": [
                {"train": "G9", "available": True, "bookable": True, "price_yuan": 900.0}
            ]}

        class Flow:
            def prepare(self, origin, destination, date, train, seat, passengers=None, max_price=0, seat_pref=""):
                calls.append((seat, seat_pref))
                return {"confirm_token": "T1", "summary": {"unit_price": 900.0, "passengers": [{"name": "张三"}]}}

            def confirm(self, token):
                return {"state": "ordered", "order_id": "ED999", "summary": {}}

        with patch.object(s.rail, "search", search), patch.object(s, "order_flow", Flow()):
            self.assertTrue(s.run_due())
        state = s.get_task(task["id"])
        self.assertEqual(state["status"], "已下单")
        self.assertEqual(state["order_result"]["order_id"], "ED999")
        self.assertNotEqual(state["order_result"]["seat"], "二等座")
        self.assertEqual(calls[0][1], "")
        self.assertIn("随机改买", state["order_result"]["note"])

    def test_fallback_all_sold_out_blocks(self):
        task = s.create_task(*self.args, auto_order=True, fallback=True)
        with patch.object(s.rail, "search", lambda *a, **k: {"trains": []}), patch.object(
            s, "order_flow", __import__("unittest.mock").mock.Mock()
        ):
            self.assertTrue(s.run_due())
        state = s.get_task(task["id"])
        self.assertEqual(state["status"], "需处理订单")
        self.assertEqual(state["order_result"]["state"], "blocked")
        self.assertIn("候补", state["order_result"]["message"])

    def test_fallback_notifies_waitlist(self):
        task = s.create_task(*self.args, auto_order=True, fallback=True)
        calls = []

        def fake_tip(*a, **k):
            calls.append(k)
            return {"dingtalk": "sent"}

        with (
            patch.object(s.rail, "search", lambda *a, **k: {"trains": []}),
            patch.object(s, "waitlist_tip", fake_tip),
        ):
            self.assertTrue(s.run_due())
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["seat"], "二等座")
        self.assertEqual(calls[0]["date"], "2026-12-25")
        self.assertEqual(s.get_task(task["id"])["status"], "需处理订单")

    def test_fire_at_waits_then_starts(self):
        task = s.create_task(*self.args, fire_at="2026-12-24 11:00")
        self.assertEqual(task["status"], "等待开枪")
        self.assertFalse(s.run_due())
        with patch.object(s, "now", lambda: "2026-12-24 11:00"):
            self.assertTrue(s.run_due())
            state = s.get_task(task["id"])
            self.assertEqual(state["status"], "监控中")
            self.assertIn("latest", state)
        self.assertEqual(s.clean_fire("2026-12-25T09:30"), "2026-12-25 09:30")
        self.assertEqual(s.clean_fire(""), "")
        with self.assertRaises(ValueError):
            s.clean_fire("明天早上")
