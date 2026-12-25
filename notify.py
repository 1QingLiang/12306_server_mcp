"""Internal adapter for a future verified order source. No public send endpoint."""

import base64
import hashlib
import hmac
import http.client
import json
import re
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from urllib.parse import quote, urlsplit

PATTERNS = {
    "dingtalk": r"https://oapi\.dingtalk\.com/robot/send\?access_token=[a-zA-Z0-9_-]+",
    "feishu": r"https://open\.feishu\.cn/open-apis/bot/v2/hook/[a-zA-Z0-9_-]+",
}


def read_channels(file):
    if not file or not Path(file).exists():
        return {}
    try:
        values = json.loads(Path(file).read_text(encoding="utf-8-sig"))
        if not isinstance(values, dict):
            return dict.fromkeys(PATTERNS)
    except (OSError, ValueError):
        return dict.fromkeys(PATTERNS)
    result = {}
    for name, pattern in PATTERNS.items():
        if name in values:
            item = values[name]
            valid = (
                isinstance(item, dict)
                and isinstance(item.get("url"), str)
                and re.fullmatch(pattern, item["url"])
                and isinstance(item.get("secret", ""), str)
            )
            result[name] = item if valid else None
    return result


def channel_status(file):
    return {
        k: "已配置，未验证" if v else "配置错误" for k, v in read_channels(file).items()
    }


def save_channels(file, values):
    """把界面提交的 {渠道: {url, secret}} 校验后写入 hooks.json（0600）。"""
    cleaned = {}
    for name, pattern in PATTERNS.items():
        item = (values or {}).get(name) or {}
        if not isinstance(item, dict):
            item = {}
        url = str(item.get("url") or "").strip()
        secret = str(item.get("secret") or "").strip()
        if not url:
            continue
        if not re.fullmatch(pattern, url):
            raise ValueError(f"{name} 的 Webhook 地址格式不正确")
        cleaned[name] = {"url": url, "secret": secret}
    path = Path(file)
    path.write_text(json.dumps(cleaned, ensure_ascii=False, indent=1), encoding="utf-8")
    try:
        path.chmod(0o600)
    except OSError:
        pass
    return cleaned


def test_channel(file, name):
    """向指定渠道发一条测试消息。"""
    info = read_channels(file).get(name)
    if not info:
        raise ValueError("该渠道未配置，或 Webhook 地址/密钥格式不对")
    url, body = payload(name, info, "火车票助手｜通知测试：配置成功，抢到票后会在这里提醒你。")
    data = post(url, body) or {}
    code = data.get("errcode", data.get("code", data.get("StatusCode", 0)))
    if code:
        raise OSError(
            "渠道返回失败：" + str(data.get("errmsg") or data.get("msg") or code)
        )
    return {"sent": True, "channel": name}


def sign(key, message):
    raw = hmac.digest(key.encode(), message.encode(), "sha256")
    return base64.b64encode(raw).decode()


def payload(name, info, text):
    url = info["url"]
    secret = info.get("secret")
    if name == "dingtalk":
        body = {"msgtype": "text", "text": {"content": text}}
        if secret:
            timestamp = str(int(time.time() * 1000))
            signature = quote(sign(secret, timestamp + "\n" + secret), safe="")
            url += f"&timestamp={timestamp}&sign={signature}"
    else:
        body = {"msg_type": "text", "content": {"text": text}}
        if secret:
            timestamp = str(int(time.time()))
            body.update(timestamp=timestamp, sign=sign(timestamp + "\n" + secret, ""))
    return url, body


def post(url, body):
    # No redirects or request logger: the URL itself contains credentials.
    parts = urlsplit(url)
    with closing(http.client.HTTPSConnection(parts.hostname, timeout=6)) as conn:
        path = parts.path + ("?" + parts.query if parts.query else "")
        conn.request(
            "POST",
            path,
            json.dumps(body, ensure_ascii=False).encode(),
            {"Content-Type": "application/json"},
        )
        resp = conn.getresponse()
        if resp.status != 200:
            raise OSError("Webhook HTTP failure")
        return json.loads(resp.read(32768))


def _deliver(db, file, ref, text):
    """向所有已配置渠道发一条文本；同一 ref 在同一渠道只发一次。"""
    key = hashlib.sha256(ref.encode()).hexdigest()
    result = {}
    for name, info in read_channels(file).items():
        if not info:
            result[name] = "invalid"
            continue
        with closing(sqlite3.connect(db)) as con:
            with con:
                con.execute(
                    "CREATE TABLE IF NOT EXISTS deliveries (ref TEXT, channel TEXT, state TEXT, PRIMARY KEY(ref,channel))"
                )
                claim = con.execute(
                    """INSERT INTO deliveries VALUES (?,?,'unknown')
                    ON CONFLICT(ref,channel) DO UPDATE SET state='unknown' WHERE state='rejected'""",
                    (key, name),
                )
                if not claim.rowcount:
                    result[name] = con.execute(
                        "SELECT state FROM deliveries WHERE ref=? AND channel=?",
                        (key, name),
                    ).fetchone()[0]
                    continue
            try:
                ack = post(*payload(name, info, text))
                code = (
                    ack.get("errcode")
                    if name == "dingtalk"
                    else ack.get("code", ack.get("StatusCode"))
                )
                state = (
                    ("sent" if code == 0 else "rejected")
                    if type(code) is int
                    else "unknown"
                )
            except (OSError, http.client.HTTPException, ValueError, AttributeError):
                state = "unknown"
            with con:
                con.execute(
                    "UPDATE deliveries SET state=? WHERE ref=? AND channel=?",
                    (state, key, name),
                )
            result[name] = state
    return result


def confirmed_order(
    db, file, *, order_id, status, train, date, origin, destination, seat
):
    """下单成功后推送（status: reserved_unpaid / issued）。"""
    titles = {
        "reserved_unpaid": "已抢到，待支付。请尽快到铁路12306核实并支付。",
        "issued": "已出票，请到铁路12306核实行程。",
    }
    if status not in titles or not order_id or not order_id.strip():
        return {}
    text = (
        f"火车票助手｜{titles[status]}\n{date} {train} {origin} → {destination} {seat}"
    )
    return _deliver(db, file, order_id, text)


def waitlist_tip(db, file, *, ref, train, date, origin, destination, seat):
    """没抢到票（该车次已无可售席别）时提醒去 12306 提交候补订单并及时支付。"""
    text = (
        "火车票助手｜未抢到票：该车次已无可售席别，请到铁路12306提交候补订单并及时支付。"
        f"\n{date} {train} {origin} → {destination} {seat}"
    )
    return _deliver(db, file, ref, text)
