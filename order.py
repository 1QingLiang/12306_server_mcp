"""12306 下单（抢票）流程。

按《Bypass 全功能逆向报告》实测的 12306 网页接口链实现：
  POST /otn/leftTicket/submitOrderRequest
  POST /otn/confirmPassenger/initDc            （读 key_check_isChange / leftTicketStr / train_location）
  POST /otn/confirmPassenger/getPassengerDTOs
  POST /otn/confirmPassenger/checkOrderInfo
  POST /otn/confirmPassenger/getQueueCount
  POST /otn/confirmPassenger/confirmSingleForQueue
  GET  /otn/confirmPassenger/queryOrderWaitTime
  POST /otn/confirmPassenger/resultOrderForDcQueue

安全约定：prepare() 只读、无副作用，返回 confirm_token 与完整摘要；confirm() 必须带上 token，
同一 token 只允许提交一次（SQLite orders 表持久化状态）。结果未知（超时）时不再重试提交。
"""

import ast
import json
import re
import secrets
import sqlite3
import time
import urllib.parse
from contextlib import closing
from datetime import datetime, timedelta, timezone

import httpx

from account import AccountError, session as account_session

SEAT_BY_NAME = {
    "商务座": "9", "一等座": "M", "二等座": "O", "硬座": "1", "硬卧": "3",
    "无座": "W", "软卧": "4", "高级软卧": "6", "软座": "2", "动卧": "F",
    "一等卧": "I", "二等卧": "J",
}
TOKEN_TTL = 300

# 12306 确认页“选座”用的座位 id：二等座 2A..2F、一等座 1A..1F、商务座 3A..3F
SEAT_CHOICES = {
    "二等座": {"靠窗": "2A", "中间": "2B", "过道": "2C"},
    "一等座": {"靠窗": "1A", "过道": "1C"},
    "商务座": {"靠窗": "3A", "过道": "3C"},
}
BED_SEATS = ("硬卧", "软卧", "高级软卧", "动卧", "一等卧", "二等卧")
BED_PREF = {"下铺": 0, "中铺": 1, "上铺": 2}
PREF_ALIAS = {
    "window": "靠窗", "aisle": "过道", "middle": "中间",
    "lower": "下铺", "mid": "中铺", "upper": "上铺",
}
PREF_NAMES = ("靠窗", "过道", "中间", "下铺", "中铺", "上铺")


def normalize_pref(pref):
    pref = (pref or "").strip()
    if pref.startswith("{"):
        return pref  # 详细选座 JSON（choose / detail / jy）
    pref = PREF_ALIAS.get(pref, pref)
    if pref and pref not in PREF_NAMES:
        raise OrderError("选座偏好可用：靠窗、过道、中间、下铺、中铺、上铺（或留空）")
    return pref


def seat_choice(seat, pref, count):
    """返回 confirmSingleForQueue 需要的 (choose_seats, seatDetailType, is_jy)。

    pref 支持两种写法：
      - 旧式中文偏好：靠窗/过道/中间/下铺/中铺/上铺
      - 新式 JSON：{"choose":"2A2F","detail":"000","jy":"J"}
    """
    pref = normalize_pref(pref)
    if pref.startswith("{"):
        try:
            data = json.loads(pref)
        except ValueError:
            data = {}
        if not isinstance(data, dict):
            data = {}
        return (
            str(data.get("choose") or ""),
            str(data.get("detail") or "000"),
            str(data.get("jy") or ""),
        )
    if not pref:
        return "", "000", ""
    if seat in BED_SEATS and pref in BED_PREF:
        counts = [0, 0, 0]
        counts[BED_PREF[pref]] = max(1, min(count, 9))
        return "", "".join(str(c) for c in counts), ""
    return SEAT_CHOICES.get(seat, {}).get(pref, ""), "000", ""


class OrderError(RuntimeError):
    """下单流程错误。消息不含乘车人证件号等个人信息。"""


def _now():
    return datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H:%M")


def _messages(payload):
    out = []
    for m in payload.get("messages") or []:
        if isinstance(m, dict):
            out.append(str(m.get("content") or m.get("message") or ""))
        elif m:
            out.append(str(m))
    text = "; ".join(x for x in out if x)
    return re.sub(r"<[^>]+>", "", text).strip()


def _js_object_after(text, marker):
    """从 initDc 的 HTML 里截出 marker 后面的第一个 JS 对象字面量并解析。

    12306 的 ticketInfoForPassengerForm / orderRequestDTO 是单引号 JS 字面量，
    里面有 null/true/false 与 \\xNN 转义，json.loads 会失败，需退化成 Python 字面量解析。
    """
    i = text.find(marker)
    if i < 0:
        return None
    i = text.find("{", i + len(marker))
    if i < 0:
        return None
    depth = 0
    quote = ""
    esc = False
    for j in range(i, len(text)):
        ch = text[j]
        if quote:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == quote:
                quote = ""
        elif ch in ("'", '"'):
            quote = ch
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                seg = text[i:j + 1]
                try:
                    return json.loads(seg)
                except ValueError:
                    pass
                src = re.sub(r"\bnull\b", "None", seg)
                src = re.sub(r"\btrue\b", "True", src)
                src = re.sub(r"\bfalse\b", "False", src)
                src = re.sub(r"\bundefined\b", "None", src)
                try:
                    return ast.literal_eval(src)
                except (ValueError, SyntaxError):
                    return None
    return None


def _js_date(ms):
    """复刻 JS new Date(ms).toString()：Fri Jan 08 2027 00:00:00 GMT+0800 (中国标准时间)。"""
    try:
        t = datetime.fromtimestamp(int(ms) / 1000, tz=timezone(timedelta(hours=8)))
    except (TypeError, ValueError, OverflowError, OSError):
        return None
    days = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
    months = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
    return "%s %s %02d %d %02d:%02d:%02d GMT+0800 (中国标准时间)" % (
        days[t.weekday()], months[t.month - 1], t.day, t.year, t.hour, t.minute, t.second
    )


def _passenger_rows(payload):
    """12306 的常用联系人形如 data.normal_passengers；未登录时 data.noLogin == "true"。"""
    data = payload.get("data") or {}
    rows = data.get("normal_passengers")
    if rows is None:
        rows = data.get("data")
    if not isinstance(rows, list):
        rows = []
    if not rows and (str(data.get("noLogin")).lower() == "true" or data.get("exMsg")):
        raise OrderError("12306 返回未登录，请重新扫码绑定：" + str(data.get("exMsg") or ""))
    return rows


def _load_passengers(client, attempts=4):
    """取常用联系人。刚扫码登录后 12306 可能短暂返回“用户未登录”，自动重试几次。"""
    last = ""
    for i in range(attempts):
        try:
            resp = client.post("/otn/confirmPassenger/getPassengerDTOs", data={"_json": "true"})
            resp.raise_for_status()
            payload = resp.json()
        except (httpx.HTTPError, ValueError):
            raise OrderError("12306 常用联系人查询暂不可用") from None
        data = payload.get("data") or {}
        rows = data.get("normal_passengers")
        if rows is None:
            rows = data.get("data")
        if not isinstance(rows, list):
            rows = []
        if rows:
            return rows
        if str(data.get("noLogin")).lower() == "true" or data.get("exMsg"):
            last = str(data.get("exMsg") or "用户未登录")
            if i + 1 < attempts:
                time.sleep(2 + 2 * i)
                try:
                    client.get("/otn/login/conf")
                except httpx.HTTPError:
                    pass
                continue
            raise OrderError(
                "12306 返回未登录（刚扫码后可能要等几秒同步），请稍后再点一次或重新扫码绑定：" + last
            )
        return rows
    raise OrderError("12306 常用联系人查询失败")


def pending_orders(store, transport=None):
    """12306 未完成订单列表（需要你到 12306 支付或取消）。"""
    try:
        client, _ = account_session(store, transport)
    except AccountError as exc:
        raise OrderError(str(exc)) from None
    try:
        resp = client.get(
            "/otn/queryOrder/queryMyOrderNoComplete", params={"_json": "true"}
        )
        resp.raise_for_status()
        payload = resp.json()
    except (httpx.HTTPError, ValueError):
        raise OrderError("12306 未完成订单查询暂不可用") from None
    finally:
        client.close()
    orders = []
    for item in ((payload.get("data") or {}).get("orderDBList")) or []:
        tickets = item.get("tickets") or []
        first = tickets[0] if tickets else {}
        dto = first.get("stationTrainDTO") or {}
        orders.append({
            "order_id": item.get("sequence_no"),
            "order_date": item.get("order_date"),
            "train": (dto.get("trainDTO") or {}).get("train_code"),
            "from": dto.get("from_station_name"),
            "to": dto.get("to_station_name"),
            "date": item.get("start_train_date_page"),
            "seat": first.get("seat_type_name"),
            "passenger": (first.get("passengerDTO") or {}).get("passenger_name"),
            "price": round((item.get("ticket_price_all") or 0) / 100, 2),
            "pay": item.get("pay_flag"),
        })
    return orders


class OrderFlow:
    def __init__(self, store, rail, transport=None, db=None):
        self.store = store
        self.rail = rail
        self.transport = transport
        self.db = db or store.db
        self._previews = {}
        self._ensure()

    def _connect(self):
        con = sqlite3.connect(self.db)
        con.row_factory = sqlite3.Row
        con.execute(
            """CREATE TABLE IF NOT EXISTS orders(
            id INTEGER PRIMARY KEY, token TEXT UNIQUE, state TEXT,
            created TEXT, updated TEXT, order_id TEXT)"""
        )
        return con

    def _ensure(self):
        with closing(self._connect()) as con, con:
            con.execute("DELETE FROM orders WHERE state='preview' AND created < datetime('now','-1 day','localtime')")

    # ---------- 只读：乘客 / 预览 ----------
    def passengers(self):
        try:
            client, _ = account_session(self.store, self.transport)
        except AccountError as exc:
            raise OrderError(str(exc)) from None
        try:
            rows = _load_passengers(client)
        finally:
            client.close()

        def mask(value):
            text = str(value or "")
            if not text:
                return ""
            return text if "*" in text else ("***" + text[-4:])

        return {
            "passengers": [
                {
                    "name": p.get("passenger_name", ""),
                    "passenger_type": p.get("passenger_type_name", ""),
                    "id_type": p.get("passenger_id_type_name", ""),
                    "id_masked": mask(p.get("passenger_id_no")),
                    "phone_masked": mask(p.get("mobile_no")),
                    "self": p.get("isUserSelf") == "Y",
                }
                for p in rows if isinstance(p, dict) and p.get("passenger_name")
            ],
            "total": len(rows),
        }

    def _raw_ticket(self, client, origin, destination, date, train_code):
        """取某车次的原始行（含 secretStr，下单必需）。"""
        rail = self.rail
        if not getattr(rail, "codes", None):
            try:
                rail.load_stations(client)
            except Exception:  # noqa: BLE001
                raise OrderError("车站表暂不可用") from None
        try:
            o_code, _ = rail.station(origin)
            d_code, _ = rail.station(destination)
        except Exception:  # noqa: BLE001
            raise OrderError("未识别车站，请使用准确站名") from None
        try:
            init = client.get("/otn/leftTicket/init")
            init.raise_for_status()
            found = re.search(
                r"""CLeftTicketUrl\s*=\s*['"](leftTicket/query[A-Za-z]?)['"]""", init.text
            )
            if not found:
                raise OrderError("公开查票页不可用")
            resp = client.get(
                "/otn/" + found.group(1),
                params={
                    "leftTicketDTO.train_date": date,
                    "leftTicketDTO.from_station": o_code,
                    "leftTicketDTO.to_station": d_code,
                    "purpose_codes": "ADULT",
                },
                headers={"Referer": str(init.url)},
            )
            resp.raise_for_status()
            payload = resp.json()
            lines = (payload.get("data") or {}).get("result") or []
            for line in lines:
                f = line.split("|")
                if len(f) > 33 and f[3] == train_code:
                    return {
                        "secret": f[0], "train_no": f[2], "train_code": f[3],
                        "from_code": f[6], "to_code": f[7],
                        "start_time": f[8], "arrive_time": f[9], "lishi": f[10],
                        "start_train_date": f[13], "from_no": f[16], "to_no": f[17],
                        "from_name": rail.names.get(f[6], origin),
                        "to_name": rail.names.get(f[7], destination),
                    }
        except OrderError:
            raise
        except (httpx.HTTPError, ValueError, KeyError):
            raise OrderError("12306 车次信息暂不可用") from None
        raise OrderError("未找到该车次，请先查询确认")

    def prepare(
        self, origin, destination, date, train, seat,
        passenger_names=None, max_price=0, seat_pref="",
    ):
        if seat not in SEAT_BY_NAME:
            raise OrderError("可用席别：" + "、".join(SEAT_BY_NAME))
        pref = normalize_pref(seat_pref)
        train = train.strip().upper()
        if not re.fullmatch("[A-Z]?[0-9]{1,5}", train):
            raise OrderError("请指定一个具体车次，例如 G1102")
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date):
            raise OrderError("日期格式应为 YYYY-MM-DD")

        try:
            client, account = account_session(self.store, self.transport)
        except AccountError as exc:
            raise OrderError(str(exc)) from None
        try:
            try:
                conf = client.get("/otn/login/conf").json()
            except (httpx.HTTPError, ValueError):
                raise OrderError("12306 登录状态查询暂不可用") from None
            info = conf.get("data") or {}
            if info.get("is_login") != "Y":
                raise OrderError("登录已失效，请重新扫码绑定")

            raw = self._raw_ticket(client, origin, destination, date, train)

            p_rows = _load_passengers(client)
        finally:
            client.close()

        if not isinstance(p_rows, list) or not p_rows:
            raise OrderError("账号下没有常用联系人，请先在铁路12306添加")
        names = [n.strip() for n in (passenger_names or []) if str(n).strip()]
        if names:
            chosen = [p for p in p_rows if isinstance(p, dict) and p.get("passenger_name") in names]
            missing = [n for n in names if not any(p.get("passenger_name") == n for p in chosen)]
            if missing:
                raise OrderError("未找到乘客：" + "、".join(missing))
        else:
            chosen = [p for p in p_rows if isinstance(p, dict) and p.get("isUserSelf") == "Y"]
            if not chosen:
                raise OrderError("请指定乘客姓名（passenger_names）")
        if not chosen:
            raise OrderError("未匹配到乘客")

        # 用公开余票接口确认车次与席别（rail 内部有校验与缓存）
        try:
            detail = self.rail.details(
                {"origin": origin, "destination": destination, "date": date, "train": train},
                _now(),
            )
        except Exception as exc:  # noqa: BLE001
            raise OrderError(str(exc) or "车次查询失败") from None
        seat_info = (detail.get("seats") or {}).get(seat)
        if not seat_info:
            raise OrderError("该车次没有此席别：" + seat)
        price = seat_info.get("price_yuan")
        available = bool(seat_info.get("available"))
        if max_price and price is not None and price > max_price:
            raise OrderError("票价超过上限")
        if not available:
            raise OrderError("该席别当前无票")

        token = secrets.token_urlsafe(16)
        snapshot = {
            "token": token, "date": date, "train": train, "seat": seat,
            "seat_code": SEAT_BY_NAME[seat], "origin": origin, "destination": destination,
            "raw": raw, "passengers": chosen, "price": price, "created": time.time(),
            "seat_pref": pref,
        }
        self._previews[token] = snapshot
        try:
            with closing(self._connect()) as con, con:
                con.execute(
                    "INSERT INTO orders(token,state,created,updated) VALUES(?,?,datetime('now','localtime'),datetime('now','localtime'))",
                    (token, "preview"),
                )
        except sqlite3.Error:
            pass

        total = (price or 0) * len(chosen)
        return {
            "confirm_token": token,
            "expires_in": TOKEN_TTL,
            "summary": {
                "date": date, "train": train, "origin": raw["from_name"],
                "destination": raw["to_name"], "departure": raw["start_time"],
                "arrival": raw["arrive_time"], "duration": raw["lishi"], "seat": seat,
                "unit_price": price, "total_price": total or None,
                "seat_pref": pref or None,
                "passengers": [
                    {"name": p.get("passenger_name"), "type": p.get("passenger_type_name")}
                    for p in chosen
                ],
            },
            "note": "尚未提交订单。请向用户复述以上车次、日期、席别、乘客与价格，确认后带 confirm_token 调用 order_confirm。",
        }

    # ---------- 写：提交订单 ----------
    def confirm(self, confirm_token):
        snap = self._previews.get(confirm_token)
        if not snap:
            raise OrderError("确认已过期或不存在，请重新 order_prepare")
        if time.time() - snap["created"] > TOKEN_TTL:
            self._previews.pop(confirm_token, None)
            raise OrderError("确认已过期，请重新 order_prepare")
        with closing(self._connect()) as con, con:
            row = con.execute("SELECT state FROM orders WHERE token=?", (confirm_token,)).fetchone()
            if row and row["state"] not in ("preview",):
                raise OrderError("该确认已提交过，请勿重复下单")
            cur = con.execute("UPDATE orders SET state='submitting',updated=datetime('now','localtime') WHERE token=? AND state='preview'", (confirm_token,))
            if cur.rowcount == 0:
                raise OrderError("该确认已提交过，请勿重复下单")

        client, account = account_session(self.store, self.transport)
        state = "failed"
        order_id = None
        extra = {}
        summary = {
            "date": snap["date"], "train": snap["train"],
            "origin": snap["raw"]["from_name"], "destination": snap["raw"]["to_name"],
            "seat": snap["seat"],
            "passengers": [p.get("passenger_name") for p in snap["passengers"]],
        }
        try:
            order_id = self._submit(client, snap, extra)
            state = "ordered"
            return {
                "state": "ordered", "order_id": order_id, "extra": extra,
                "summary": summary,
                "next": "订单已提交，请立即到铁路12306 完成支付（待支付状态下不保证座位）。",
            }
        except OrderError as exc:
            state = "unknown" if extra.get("submitted") else "failed"
            if state == "unknown" or "订单结果未知" in str(exc):
                found = self._recover_order(client, snap)
                if found:
                    state = "ordered"
                    order_id = found
                    return {
                        "state": "ordered", "order_id": found, "extra": extra,
                        "summary": summary,
                        "next": "订单已提交，请立即到铁路12306 完成支付（待支付状态下不保证座位）。",
                    }
            try:
                exc.order_state = state
            except AttributeError:
                pass
            raise
        finally:
            client.close()
            self._previews.pop(confirm_token, None)
            with closing(self._connect()) as con, con:
                con.execute(
                    "UPDATE orders SET state=?,order_id=?,updated=datetime('now','localtime') WHERE token=?",
                    (state, order_id, confirm_token),
                )

    def _recover_order(self, client, snap):
        """结果不确定时，去 12306“未完成订单”里找有没有刚提交的订单。"""
        try:
            resp = client.get(
                "/otn/queryOrder/queryMyOrderNoComplete", params={"_json": "true"}
            )
            if resp.status_code != 200:
                return None
            payload = resp.json()
        except (httpx.HTTPError, ValueError):
            return None
        for item in ((payload.get("data") or {}).get("orderDBList")) or []:
            for tk in item.get("tickets") or []:
                dto = tk.get("stationTrainDTO") or {}
                code = (dto.get("trainDTO") or {}).get("train_code")
                if code == snap["train"]:
                    return str(item.get("sequence_no") or "") or None
        return None

    def _submit(self, client, snap, extra):
        raw = snap["raw"]
        date = snap["date"]
        seat_code = snap["seat_code"]
        try:
            # 1) 提交订单请求
            resp = client.post(
                "/otn/leftTicket/submitOrderRequest",
                data={
                    "secretStr": urllib.parse.unquote(raw["secret"]),
                    "train_date": date,
                    "back_train_date": _now()[:10],
                    "tour_flag": "dc",
                    "purpose_codes": "ADULT",
                    "query_from_station_name": raw["from_name"],
                    "query_to_station_name": raw["to_name"],
                    "undefined": "",
                },
            )
            resp.raise_for_status()
            payload = resp.json()
            data_val = str(payload.get("data") if payload.get("data") is not None else "").strip()
            if payload.get("status") is not True or data_val not in ("0", "N", ""):
                raise OrderError(
                    "提交订单请求被拒绝："
                    + (data_val or _messages(payload) or "12306 未允许该车次下单")
                )

            # 2) initDc 拿确认页关键参数（12306 给的是单引号 JS 字面量）
            resp = client.post("/otn/confirmPassenger/initDc", data={"_json": "true"})
            resp.raise_for_status()
            text = resp.text
            token_m = re.search(r"globalRepeatSubmitToken\s*=\s*'([^']+)'", text)
            form = _js_object_after(text, "ticketInfoForPassengerForm")
            order = _js_object_after(text, "orderRequestDTO") or {}
            if not token_m or not form:
                raise OrderError("确认页解析失败，可能已被 12306 拒绝")
            left_ticket = form.get("leftTicketStr") or ""
            key_check = form.get("key_check_isChange") or ""
            train_location = form.get("train_location") or ""
            purpose = form.get("purpose_codes") or "00"
            if not (left_ticket and key_check and train_location):
                raise OrderError("确认页缺少下单参数")

            # 3) 构造乘车人串
            pt, op = [], []
            for p in snap["passengers"]:
                pt.append(
                    ",".join([
                        seat_code, "0", str(p.get("passenger_type", "")),
                        str(p.get("passenger_name", "")),
                        str(p.get("passenger_id_type_code", "")),
                        str(p.get("passenger_id_no", "")),
                        str(p.get("mobile_no", "") or p.get("phone_no", "")),
                        "N", str(p.get("allEncStr", "")),
                    ])
                )
                op.append(
                    ",".join([
                        str(p.get("passenger_name", "")),
                        str(p.get("passenger_id_type_code", "")),
                        str(p.get("passenger_id_no", "")),
                        str(p.get("passenger_type", "")),
                    ]) + "_"
                )
            passenger_ticket_str = "_".join(pt)
            old_passenger_str = "".join(op)

            # 4) 校验订单
            resp = client.post(
                "/otn/confirmPassenger/checkOrderInfo",
                data={
                    "cancel_flag": "2", "bed_order": "",
                    "passengerTicketStr": passenger_ticket_str,
                    "oldPassengerStr": old_passenger_str, "rand_code": "",
                    "whatsSelect": "1", "tour_flag": "dc", "_json": "true",
                },
            )
            resp.raise_for_status()
            info = resp.json()
            info_data = info.get("data") or {}
            if not info_data.get("submitStatus"):
                raise OrderError("订单校验未通过：" + (_messages(info) or "请稍后再试"))

            # 5) 排队人数（leftTicket 用 ypInfoDetail；train_date 为 JS Date.toString 格式）
            queue_data = {
                "train_date": _js_date((order.get("train_date") or {}).get("time")) or date,
                "train_no": order.get("train_no") or raw["train_no"],
                "stationTrainCode": order.get("station_train_code") or raw["train_code"],
                "seatType": seat_code,
                "fromStationTelecode": order.get("from_station_telecode") or raw["from_code"],
                "toStationTelecode": order.get("to_station_telecode") or raw["to_code"],
                "leftTicket": ((form.get("queryLeftTicketRequestDTO") or {}).get("ypInfoDetail"))
                or left_ticket,
                "purpose_codes": purpose,
                "train_location": train_location,
                "_json": "true",
            }
            if info_data.get("isCheckOrderInfo") is not None:
                queue_data["isCheckOrderInfo"] = info_data["isCheckOrderInfo"]
            resp = client.post("/otn/confirmPassenger/getQueueCount", data=queue_data)
            resp.raise_for_status()
            queue = resp.json()
            if queue.get("status") is False:
                raise OrderError("排队查询失败：" + (_messages(queue) or "请稍后再试"))
            extra["queue"] = (queue.get("data") or {}).get("count")

            choose_seats, seat_detail, seat_jy = seat_choice(
                snap["seat"], snap.get("seat_pref") or "", len(snap["passengers"])
            )

            # 6) 确认提交
            resp = client.post(
                "/otn/confirmPassenger/confirmSingleForQueue",
                data={
                    "passengerTicketStr": passenger_ticket_str,
                    "oldPassengerStr": old_passenger_str,
                    "randCode": "",
                    "purpose_codes": purpose,
                    "key_check_isChange": key_check,
                    "leftTicketStr": left_ticket,
                    "train_location": train_location,
                    "choose_seats": choose_seats,
                    "seatDetailType": seat_detail,
                    "is_jy": seat_jy or "N",
                    "is_cj": "",
                    "encryptedData": "",
                    "whatsSelect": "1",
                    "roomType": "00",
                    "dwAll": "N",
                    "_json": "true",
                },
            )
            resp.raise_for_status()
            sub = resp.json()
            sub_data = sub.get("data") or {}
            if not sub_data.get("submitStatus"):
                raise OrderError(
                    "提交订单失败：" + (_messages(sub) or sub_data.get("errMsg") or "请稍后再试")
                )
            extra["submitted"] = True

            # 7) 轮询排队结果
            order_id = sub_data.get("orderId") or None
            for _ in range(12):
                resp = client.get(
                    "/otn/confirmPassenger/queryOrderWaitTime",
                    params={
                        "random": str(int(time.time() * 1000)),
                        "tourFlag": "dc", "_json": "true",
                    },
                )
                resp.raise_for_status()
                data = resp.json().get("data") or {}
                order_id = data.get("orderId") or order_id
                if data.get("waitTime") == -1 and order_id:
                    break
                if data.get("waitTime") is not None and data.get("waitTime") >= 0:
                    extra["wait_time"] = data.get("waitTime")
                time.sleep(1.2)
            if not order_id:
                # 排队轮询没拿到订单号时，从“未完成订单”里兜底找
                try:
                    resp = client.get(
                        "/otn/queryOrder/queryMyOrderNoComplete", params={"_json": "true"}
                    )
                    rows = ((resp.json().get("data") or {}).get("orderDBList")) or []
                    ids = [x.get("sequence_no") for x in rows if x.get("sequence_no")]
                    if ids:
                        order_id = ids[0]
                except (httpx.HTTPError, ValueError):
                    pass
            if not order_id:
                raise OrderError("排队中，暂未拿到订单号，请稍后在 12306 查未支付订单")

            # 8) 通知订单队列系统（best-effort）
            try:
                client.post(
                    "/otn/confirmPassenger/resultOrderForDcQueue",
                    data={"orderSequence_no": order_id, "_json": "true"},
                )
            except httpx.HTTPError:
                pass
            return order_id
        except httpx.HTTPError:
            raise OrderError("12306 网络异常，订单结果未知，请到铁路12306核对未支付订单") from None
        except (ValueError, KeyError):
            raise OrderError("12306 返回格式异常，订单结果未知，请到铁路12306核对") from None
