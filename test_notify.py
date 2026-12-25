import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import notify


class Alerts(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.db = temp.name + "/test.db"
        self.file = Path(temp.name) / "channels.json"
        self.config = {
            "dingtalk": {
                "url": "https://oapi.dingtalk.com/robot/send?access_token=sample",
                "secret": "secret1",
            },
            "feishu": {
                "url": "https://open.feishu.cn/open-apis/bot/v2/hook/example",
                "secret": "secret2",
            },
        }
        self.file.write_text(json.dumps(self.config))
        self.order = {
            "order_id": "private123",
            "status": "reserved_unpaid",
            "train": "G123",
            "date": "2026-12-25",
            "origin": "北京南",
            "destination": "上海虹桥",
            "seat": "二等座",
        }

    def send(self):
        return notify.confirmed_order(self.db, self.file, **self.order)

    @patch("notify.post")
    def test_only_orders(self, post):
        for state in ("available", "queued", "submitted", "cancelled", "standby"):
            self.order["status"] = state
            self.assertEqual(self.send(), {})
        post.assert_not_called()

    @patch("notify.post")
    def test_signed_and_deduplicated(self, post):
        post.side_effect = [{"errcode": 0}, {"code": 0}]
        self.assertEqual(self.send(), {"dingtalk": "sent", "feishu": "sent"})
        self.order["status"] = "issued"
        self.send()
        self.assertEqual(post.call_count, 2)
        url, msg = post.call_args_list[0].args
        self.assertIn("&sign=", url)
        self.assertIn("待支付", msg["text"]["content"])
        self.assertNotIn("private123", str(msg))
        url, msg = post.call_args_list[1].args
        self.assertIn("sign", msg)
        self.assertIn("timestamp", msg)
        self.assertEqual(msg["msg_type"], "text")

    @patch("notify.post")
    def test_waitlist_tip(self, post):
        post.side_effect = [{"errcode": 0}, {"code": 0}]
        got = notify.waitlist_tip(
            self.db, self.file, ref="waitlist:1:2026-12-25:二等座",
            train="G123", date="2026-12-25", origin="北京南",
            destination="上海虹桥", seat="二等座",
        )
        self.assertEqual(got, {"dingtalk": "sent", "feishu": "sent"})
        url, msg = post.call_args_list[0].args
        text = msg["text"]["content"]
        self.assertIn("候补", text)
        self.assertIn("支付", text)
        self.assertIn("G123", text)
        same = notify.waitlist_tip(
            self.db, self.file, ref="waitlist:1:2026-12-25:二等座",
            train="G123", date="2026-12-25", origin="北京南",
            destination="上海虹桥", seat="二等座",
        )
        self.assertEqual(same, {"dingtalk": "sent", "feishu": "sent"})
        self.assertEqual(post.call_count, 2)

    @patch("notify.post")
    def test_partial_failure(self, post):
        post.side_effect = [TimeoutError(), {"code": 123}]
        self.assertEqual(self.send(), {"dingtalk": "unknown", "feishu": "rejected"})
        post.side_effect = [{"code": 0}]
        self.assertEqual(self.send(), {"dingtalk": "unknown", "feishu": "sent"})
        self.assertEqual(post.call_count, 3)

    @patch("notify.post")
    def test_bad_config(self, post):
        self.config["feishu"]["url"] = "https://open.feishu.cn.evil.test/hook/id"
        self.file.write_text(json.dumps(self.config))
        post.return_value = {"errcode": 0}
        self.assertEqual(self.send(), {"dingtalk": "sent", "feishu": "invalid"})
        self.assertEqual(post.call_count, 1)
