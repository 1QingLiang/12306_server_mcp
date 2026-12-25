"""12306 扫码登录与会话加密存储。

流程来自《Bypass 全功能逆向报告》（2026-12-25 抓包实测）：
  GET  /otn/login/conf                    -> is_login
  POST /passport/web/create-qr64  appid=otn -> {uuid, image(base64 png), result_code}
  POST /passport/web/checkqr      uuid,appid=otn -> result_code 0/1/2/3
  GET  /otn/login/userLogin               -> 302 /otn/passport?redirect=...
  POST /passport/web/auth/uamtk   appid=otn -> newapptk
  POST /otn/uamauthclient         tk=...    -> username
  GET  /otn/login/conf                    -> is_login=Y, user_name, name, uKey
"""

import json
import os
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from threading import Lock

import httpx
from cryptography.fernet import Fernet

BASE = "https://kyfw.12306.cn"
QR_TTL = 300
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/159.0.0.0 Safari/537.36 Edg/159.0.0.0"
)
DEFAULT_HEADERS = {
    "User-Agent": UA,
    "Accept": "*/*",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8,en-GB;q=0.7,en-US;q=0.6",
    "Referer": "https://kyfw.12306.cn/otn/resources/login.html",
}
XHR_HEADERS = {
    "Origin": "https://kyfw.12306.cn",
    "X-Requested-With": "XMLHttpRequest",
    "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
}
PASSPORT_HEADERS = XHR_HEADERS | {
    "Referer": "https://kyfw.12306.cn/otn/passport?redirect=/otn/login/userLogin",
}


class AccountError(RuntimeError):
    """账号/登录错误。消息不含会话、令牌或二维码内容。"""


def new_client(transport=None):
    return httpx.Client(
        base_url=BASE,
        timeout=15,
        transport=transport,
        trust_env=False,
        follow_redirects=False,
        headers=DEFAULT_HEADERS,
    )


def cookie_list(client):
    return [
        {"name": c.name, "value": c.value, "domain": c.domain, "path": c.path}
        for c in client.cookies.jar
    ]


def apply_cookies(client, cookies):
    for c in cookies or []:
        if isinstance(c, dict) and c.get("name"):
            client.cookies.set(
                c["name"], c.get("value", ""), domain=c.get("domain") or "",
                path=c.get("path") or "/",
            )


class AccountStore:
    """单账号会话：tasks.db 的 account 表；cookie 用 Fernet 加密，密钥文件与数据库分离。"""

    def __init__(self, db, key_file=None):
        self.db = db
        self.key_file = Path(key_file or Path(db).with_name("session.key"))

    def _fernet(self):
        if not self.key_file.exists():
            self.key_file.write_bytes(Fernet.generate_key())
            os.chmod(self.key_file, 0o600)
        return Fernet(self.key_file.read_bytes())

    def _connect(self):
        con = sqlite3.connect(self.db)
        con.row_factory = sqlite3.Row
        con.execute(
            """CREATE TABLE IF NOT EXISTS account(
            id INTEGER PRIMARY KEY CHECK(id=1), username TEXT, name TEXT,
            cookies TEXT, updated_at TEXT)"""
        )
        return con

    def save(self, username, name, cookies):
        token = self._fernet().encrypt(json.dumps(cookies).encode()).decode()
        with closing(self._connect()) as con, con:
            con.execute(
                """INSERT INTO account(id,username,name,cookies,updated_at)
                VALUES(1,?,?,?,datetime('now','localtime'))
                ON CONFLICT(id) DO UPDATE SET username=excluded.username,
                name=excluded.name,cookies=excluded.cookies,updated_at=excluded.updated_at""",
                (username, name, token),
            )

    def load(self):
        with closing(self._connect()) as con:
            row = con.execute("SELECT * FROM account WHERE id=1").fetchone()
        if not row:
            return None
        try:
            cookies = json.loads(self._fernet().decrypt(row["cookies"].encode()))
        except Exception:  # noqa: BLE001 - 密钥轮换或数据损坏都视为未绑定
            return None
        return {
            "username": row["username"],
            "name": row["name"],
            "cookies": cookies,
            "updated_at": row["updated_at"],
        }

    def clear(self):
        with closing(self._connect()) as con, con:
            con.execute("DELETE FROM account WHERE id=1")


class QrLogin:
    """扫码登录状态机：start() 取二维码，poll() 轮询并完成登录。"""

    def __init__(self, store: AccountStore, transport=None):
        self.store = store
        self.transport = transport
        self._sessions = {}
        self._lock = Lock()

    def start(self) -> dict:
        client = new_client(self.transport)
        try:
            client.get("/otn/login/conf").raise_for_status()
            resp = client.post("/passport/web/create-qr64", data={"appid": "otn"}, headers=XHR_HEADERS)
            resp.raise_for_status()
            data = resp.json()
        except (httpx.HTTPError, ValueError):
            client.close()
            raise AccountError("12306 登录服务暂不可用，请稍后再试") from None
        if str(data.get("result_code")) != "0" or not data.get("image") or not data.get("uuid"):
            client.close()
            raise AccountError("获取登录二维码失败：" + str(data.get("result_message") or ""))
        with self._lock:
            self._drop_expired()
            self._sessions[data["uuid"]] = {"client": client, "started": time.monotonic()}
        return {
            "login_id": data["uuid"],
            "image_base64": data["image"],
            "expires_in": QR_TTL,
            "guide": "请展示二维码，用已登录的铁路12306 App 扫码并在手机上确认。二维码约5分钟有效。",
        }

    def _drop_expired(self):
        now = time.monotonic()
        for key in [k for k, v in self._sessions.items() if now - v["started"] > QR_TTL]:
            self._sessions.pop(key, None)["client"].close()

    def _close(self, login_id):
        with self._lock:
            session = self._sessions.pop(login_id, None)
        if session:
            try:
                session["client"].close()
            except Exception:  # noqa: BLE001
                pass

    def poll(self, login_id: str) -> dict:
        with self._lock:
            session = self._sessions.get(login_id)
        if not session:
            raise AccountError("登录会话不存在或已过期，请重新获取二维码")
        client = session["client"]
        try:
            resp = client.post("/passport/web/checkqr", data={"uuid": login_id, "appid": "otn"}, headers=XHR_HEADERS)
            resp.raise_for_status()
            data = resp.json()
        except (httpx.HTTPError, ValueError):
            raise AccountError("12306 登录状态查询暂不可用，请稍后重试") from None
        code = str(data.get("result_code"))
        if code == "0":
            return {"state": "waiting", "message": "等待扫码"}
        if code == "1":
            return {"state": "scanned", "message": "已扫码，请在手机上确认"}
        if code == "3":
            self._close(login_id)
            return {"state": "expired", "message": "二维码已失效，请重新获取"}
        if code != "2":
            return {"state": "error", "message": str(data.get("result_message") or "登录失败")}
        try:
            return self._finish(login_id, client)
        except AccountError as exc:
            # 已扫码但确认步骤暂时失败：保留会话，让前端继续轮询重试（无需再扫一次）
            return {"state": "confirming", "message": "已扫码，正在确认登录：" + str(exc)}

    def _finish(self, login_id, client):
        try:
            client.get("/otn/login/userLogin")
            resp = client.post(
                "/passport/web/auth/uamtk", data={"appid": "otn"}, headers=PASSPORT_HEADERS
            )
            if resp.status_code != 200:
                raise AccountError(f"登录凭证换取失败（HTTP {resp.status_code}）")
            app = resp.json()
            newapptk = app.get("newapptk")
            if not newapptk:
                raise AccountError("登录凭证换取失败：" + str(app.get("result_message") or ""))
            resp = client.post(
                "/otn/uamauthclient", data={"tk": newapptk}, headers=PASSPORT_HEADERS
            )
            if resp.status_code != 200:
                raise AccountError(f"账号会话兑换失败（HTTP {resp.status_code}）")
            auth = resp.json()
            if str(auth.get("result_code")) not in ("0", "0.0"):
                raise AccountError("账号校验失败：" + str(auth.get("result_message") or ""))
            conf = client.get("/otn/login/conf").json()
            info = conf.get("data") or {}
            if info.get("is_login") != "Y":
                raise AccountError("登录状态确认失败，请重新扫码")
            username = str(info.get("user_name") or auth.get("username") or "")
            name = str(info.get("name") or auth.get("username") or "")
        except AccountError:
            raise
        except (httpx.HTTPError, ValueError, AttributeError):
            raise AccountError("12306 登录确认暂不可用，请稍后重试") from None
        self.store.save(username, name, cookie_list(client))
        self._close(login_id)
        return {"state": "success", "username": username, "name": name}


def session(store: AccountStore, transport=None):
    """返回 (已加载 cookie 的 httpx.Client, 账号信息)；未绑定时抛 AccountError。"""
    account = store.load()
    if not account:
        raise AccountError("尚未绑定 12306 账号，请先扫码登录")
    client = new_client(transport)
    apply_cookies(client, account.get("cookies"))
    return client, account


def check_session(store: AccountStore, transport=None) -> dict:
    """GET /otn/login/conf 确认 is_login 仍为 Y。"""
    client, account = session(store, transport)
    try:
        resp = client.get("/otn/login/conf")
        resp.raise_for_status()
        info = resp.json().get("data") or {}
    except (httpx.HTTPError, ValueError):
        raise AccountError("12306 登录状态查询暂不可用，请稍后重试") from None
    finally:
        client.close()
    return {
        "bound": True,
        "valid": info.get("is_login") == "Y",
        "username": account["username"],
        "name": account["name"],
        "updated_at": account.get("updated_at"),
    }
