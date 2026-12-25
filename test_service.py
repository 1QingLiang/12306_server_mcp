import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

import anyio
import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client


class Service(unittest.TestCase):
    def test_roundtrip(self):
        with (
            patch.dict(os.environ, {"NO_PROXY": "127.0.0.1"}),
            tempfile.TemporaryDirectory() as tmp,
        ):
            with socket.socket() as sock:
                sock.bind(("127.0.0.1", 0))
                port = sock.getsockname()[1]
            url = f"http://127.0.0.1:{port}/mcp"

            async def run(first):
                async with (
                    streamablehttp_client(url) as (r, w, _),
                    ClientSession(r, w) as c,
                ):
                    await c.initialize()
                    self.assertTrue(
                        {
                            "sale_time",
                            "train_details",
                            "update_task",
                            "query_trains",
                            "start_task",
                            "pause_task",
                            "cancel_task",
                            "account_login_start",
                            "account_login_poll",
                            "account_status",
                            "account_logout",
                            "account_passengers",
                            "order_prepare",
                            "order_confirm",
                        }
                        <= {t.name for t in (await c.list_tools()).tools}
                    )

                    async def call(name, **args):
                        res = await c.call_tool(name, args)
                        self.assertFalse(res.isError, res.content)
                        return res.structuredContent

                    status = await call("service_status")
                    self.assertTrue(status["ordering"])
                    self.assertFalse(status["bound"])
                    self.assertFalse((await call("account_status"))["bound"])
                    self.assertEqual((await call("account_logout"))["bound"], False)
                    for method in ("qr", "sms"):
                        result = await call("official_login_guide", method=method)
                        self.assertEqual(
                            result["url"],
                            "https://kyfw.12306.cn/otn/resources/login.html",
                        )
                        self.assertFalse(result["cloud_bound"])
                        self.assertFalse(result["code_sent"])
                    self.assertTrue(
                        (
                            await c.call_tool(
                                "official_login_guide", {"method": "other"}
                            )
                        ).isError
                    )
                    if first:
                        trip = {
                            "origin": "上海",
                            "destination": "北京",
                            "date": "2099-01-01",
                            "seat": "二等座",
                        }
                        for field, value in (
                            ("date", "2000-01-01"),
                            ("origin", "北京"),
                            ("start", "25:00"),
                        ):
                            self.assertTrue(
                                (
                                    await c.call_tool(
                                        "create_task", trip | {field: value}
                                    )
                                ).isError
                            )
                        a = await call("create_task", **trip)
                        self.assertEqual(a["status"], "等待预售")
                        self.assertEqual(a, await call("create_task", **trip))
                        changed = await call(
                            "update_task", task_id=a["id"], max_price=550
                        )
                        self.assertEqual(changed["max_price"], 550)
                    else:
                        self.assertEqual(
                            (await call("list_tasks"))["tasks"][0]["max_price"], 550
                        )
                        self.assertEqual(
                            (await call("get_task", task_id=1))["origin"], "上海"
                        )
                        self.assertEqual(
                            (await call("cancel_task", task_id=1))["status"],
                            "已取消",
                        )
                        self.assertEqual((await call("list_tasks"))["tasks"], [])

            for first in [True, False]:
                p = subprocess.Popen(
                    [
                        sys.executable,
                        "-m",
                        "uvicorn",
                        "service:app",
                        "--port",
                        str(port),
                        "--log-level",
                        "error",
                    ],
                    env=dict(os.environ, DB_PATH=tmp + "/test.db"),
                )
                try:
                    with httpx.Client(trust_env=False) as client:
                        for _ in range(150):
                            self.assertIsNone(p.poll())
                            try:
                                if client.get(f"http://127.0.0.1:{port}/railway/").status_code == 200:
                                    break
                            except httpx.ConnectError:
                                time.sleep(0.05)
                        self.assertEqual(
                            client.get(f"http://127.0.0.1:{port}/railway/").status_code,
                            200,
                        )
                        web = client.get(f"http://127.0.0.1:{port}/railway/api/status")
                        self.assertEqual(web.status_code, 200)
                        self.assertEqual(web.json()["version"], "0.5.0")
                    anyio.run(run, first)
                finally:
                    p.terminate()
                    p.wait()
