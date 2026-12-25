import os
import tempfile
import unittest

import httpx

from account import AccountError, AccountStore, QrLogin, check_session


def make_transport(checks):
    state = {"check": 0}

    def handler(request):
        path = request.url.path
        if path == "/otn/login/conf":
            logged = "tk" in request.headers.get("cookie", "")
            return httpx.Response(
                200,
                json={"data": {"is_login": "Y" if logged else "N", "user_name": "u1", "name": "张三"}},
            )
        if path == "/passport/web/create-qr64":
            return httpx.Response(200, json={"result_code": "0", "image": "iVBORw0KGgoAAAANSUhEUg==", "uuid": "uuid-1"})
        if path == "/passport/web/checkqr":
            code = checks[min(state["check"], len(checks) - 1)]
            state["check"] += 1
            body = {"result_code": code, "result_message": "m"}
            if code == "2":
                body["uamtk"] = "UAMTK"
            headers = {"set-cookie": "uamtk=UAMTK; Path=/passport"} if code == "2" else {}
            return httpx.Response(200, json=body, headers=headers)
        if path == "/otn/login/userLogin":
            return httpx.Response(302, headers={"location": "https://kyfw.12306.cn/otn/passport?redirect=/otn/login/userLogin"})
        if path == "/passport/web/auth/uamtk":
            return httpx.Response(200, json={"result_code": 0, "newapptk": "NEWAPPTK"})
        if path == "/otn/uamauthclient":
            assert request.content == b"tk=NEWAPPTK"
            return httpx.Response(
                200,
                json={"result_code": 0, "username": "张三", "apptk": "NEWAPPTK"},
                headers={"set-cookie": "tk=NEWAPPTK; Path=/otn"},
            )
        raise AssertionError("unexpected " + path)

    return httpx.MockTransport(handler)


class AccountTest(unittest.TestCase):
    def test_qr_login_flow_and_encrypted_store(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = AccountStore(os.path.join(tmp, "t.db"))
            transport = make_transport(["0", "1", "2"])
            qr = QrLogin(store, transport)
            start = qr.start()
            self.assertEqual(start["login_id"], "uuid-1")
            self.assertTrue(start["image_base64"])
            self.assertEqual(qr.poll("uuid-1")["state"], "waiting")
            self.assertEqual(qr.poll("uuid-1")["state"], "scanned")
            done = qr.poll("uuid-1")
            self.assertEqual(done["state"], "success")
            self.assertEqual(done["username"], "u1")
            self.assertEqual(done["name"], "张三")
            account = store.load()
            self.assertEqual(account["username"], "u1")
            self.assertTrue(any(c["name"] == "tk" for c in account["cookies"]))
            # 会话加密保存：sqlite 里不能出现明文 cookie 或明文应用令牌
            raw = open(os.path.join(tmp, "t.db"), "rb").read()
            self.assertNotIn(b"NEWAPPTK", raw)
            self.assertNotIn(b"JSESSIONID", raw)
            if os.name != "nt":  # Windows 上 chmod 不生效
                self.assertEqual(oct(os.stat(os.path.join(tmp, "session.key")).st_mode & 0o777), "0o600")
            state = check_session(store, make_transport(["2"]))
            self.assertTrue(state["valid"])

    def test_expired_and_unknown_login(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = AccountStore(os.path.join(tmp, "t.db"))
            qr = QrLogin(store, make_transport(["3"]))
            qr.start()
            self.assertEqual(qr.poll("uuid-1")["state"], "expired")
            with self.assertRaises(AccountError):
                qr.poll("uuid-1")  # 会话已清理
            with self.assertRaises(AccountError):
                check_session(store)

    def test_logout_clears_account(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = AccountStore(os.path.join(tmp, "t.db"))
            store.save("u1", "张三", [{"name": "tk", "value": "x", "domain": "", "path": "/"}])
            self.assertIsNotNone(store.load())
            store.clear()
            self.assertIsNone(store.load())
            with self.assertRaises(AccountError):
                check_session(store)


if __name__ == "__main__":
    unittest.main()
