"""Read-only adapter for the public 12306 left-ticket page."""

import re
import time
from datetime import datetime, timedelta
from threading import Lock
from urllib.parse import urlencode

import httpx

from details import CLOCK, SEATS, PublicDetails, QueryError, UpstreamError, seat_info

TYPES = {"高铁": ("G",), "动车": ("D",), "城际": ("C",)}
FIELDS = ("origin", "destination", "date", "start", "end", "seat", "train")
ROOT = "https://kyfw.12306.cn/otn/"


def validate(raw, now):
    trip = {k: raw.get(k, "").strip() for k in FIELDS}
    trip["train"] = trip["train"].upper()
    for k, v in [("start", "00:00"), ("end", "23:59")]:
        if k not in raw:
            trip[k] = v
    if trip["seat"] not in SEATS:
        raise QueryError("可用席别：" + "、".join(SEATS))
    if trip["origin"] == trip["destination"] or not all(
        re.fullmatch(r"[\u3400-\u9fff]{1,30}", trip[k])
        for k in ("origin", "destination")
    ):
        raise QueryError("请提供不同的中文出发地和目的地")
    if trip["train"] and trip["train"] not in TYPES:
        codes = [c for c in trip["train"].split(",") if c]
        if len(codes) > 20 or not all(re.fullmatch("[A-Z]?[0-9]{1,5}", c) for c in codes):
            raise QueryError("请指定车次（可逗号分隔多个）、高铁、动车、城际或留空")
        trip["train"] = ",".join(dict.fromkeys(codes))
    for key, fmt in [("date", "%Y-%m-%d"), ("start", "%H:%M"), ("end", "%H:%M")]:
        try:
            if datetime.strptime(trip[key], fmt).strftime(fmt) != trip[key]:
                raise ValueError
        except ValueError:
            raise QueryError("请使用 YYYY-MM-DD 和 HH:MM 格式") from None
    if trip["start"] > trip["end"] or trip["date"] + " " + trip["end"] < now:
        raise QueryError("请提供尚未结束的同日出发时间段")
    budget = raw.get("max_price", 0)
    if not isinstance(budget, (int, float)) or not 0 <= budget <= 100000:
        raise QueryError("最高票价应在0到100000元之间，0表示不限")
    trip["max_price"] = budget
    return trip


def days_left(date, now):
    return (datetime.fromisoformat(date) - datetime.fromisoformat(now[:10])).days


def decode(payload, names):
    data = payload["data"]
    if payload["status"] is not True or not isinstance(data["result"], list):
        raise UpstreamError("车次查询未成功，稍后重试")
    rows = []
    for line in data["result"]:
        f = line.split("|")
        if (
            len(f) < 34
            or not re.fullmatch("[A-Z0-9]{1,8}", f[3])
            or not all(re.fullmatch(CLOCK, v) for v in f[8:10])
            or not re.fullmatch(r"[0-9]{2}:[0-5][0-9]", f[10])
        ):
            raise UpstreamError("车次格式变化，暂不能判断余票")
        seats = seat_info(f)
        meta = {
            "no": f[2],
            "origin": f[6],
            "destination": f[7],
        }
        rows.append(
            (
                {
                    "train": f[3],
                    "origin": names[f[6]],
                    "destination": names[f[7]],
                    "departure": f[8],
                    "arrival": f[9],
                    "duration": f[10],
                },
                seats,
                f[11] == "Y",
                meta,
            )
        )
    return rows


class Rail:
    def __init__(self, transport=None):
        self.transport = transport
        self.extra = PublicDetails(transport)
        self.lock = Lock()
        self.codes = {}
        self.names = {}
        self.cities = set()
        self.cache = {}
        self.retry_at = 0
        self.last_ok = None
        self.station_expiry = 0

    def station(self, value):
        exact = value.endswith("站") and value[:-1] in self.codes
        name = value[:-1] if exact else value
        if name not in self.codes:
            raise QueryError("未识别车站，请改用准确站名：" + value)
        return self.codes[name], name if exact or name not in self.cities else None

    def load_stations(self, client):
        text = (
            client.get("resources/js/framework/station_name.js").raise_for_status().text
        )
        codes = {}
        cities = set()
        for part in text.split("@")[1:]:
            f = part.split("|")
            if len(f) >= 8 and re.fullmatch("[A-Z]{3}", f[2]):
                codes[f[1]] = f[2]
                cities.add(f[7])
        if not codes:
            raise UpstreamError("车站表暂不可用")
        self.codes = codes
        self.cities = cities
        self.names = {v: k for k, v in codes.items()}
        self.station_expiry = time.monotonic() + 86400

    def exact_origin(self, station):
        with self.lock:
            if time.monotonic() < self.retry_at:
                raise QueryError("暂缓查询")
            if time.monotonic() >= self.station_expiry:
                try:
                    with httpx.Client(
                        base_url=ROOT,
                        timeout=6,
                        transport=self.transport,
                        trust_env=False,
                    ) as client:
                        self.load_stations(client)
                except (httpx.HTTPError, UpstreamError):
                    self.retry_at = time.monotonic() + 900
                    raise QueryError("车站表暂不可用") from None
            return self.station(station)[1] is not None

    def fetch(self, client, key):
        date, origin, destination = key
        init = client.get("leftTicket/init").raise_for_status()
        path = re.search(
            r"""CLeftTicketUrl\s*=\s*['"](leftTicket/query[A-Za-z]?)['"]""", init.text
        )
        if not path:
            raise UpstreamError("公开查票页不可用，请前往铁路12306核实")
        params = {
            "leftTicketDTO.train_date": date,
            "leftTicketDTO.from_station": origin,
            "leftTicketDTO.to_station": destination,
            "purpose_codes": "ADULT",
        }
        resp = client.get(
            path[1], params=params, headers={"Referer": str(init.url)}
        ).raise_for_status()
        return decode(resp.json(), self.names)

    def sales(self, station, date, now):
        return self.extra.sales(station, date, now)

    def details(self, raw, now):
        if not raw.get("train") or raw["train"] in TYPES:
            raise QueryError("请指定一个具体车次")
        return self.search(raw | {"seat": "二等座"}, now, detail=True)

    def search(self, raw, now, offset=0, limit=10, only_available=False, detail=False):
        sort_by = raw.get("sort_by", "available")
        if sort_by not in ("available", "price", "departure", "duration", "arrival"):
            raise QueryError("不支持的排序方式")
        trip = validate(raw, now)
        if days_left(trip["date"], now) >= 15:
            raise QueryError("超出常规15天预售窗口，可先创建监控任务")
        if not 1 <= limit <= 20 or not 0 <= offset <= 5000:
            raise QueryError("limit 应为 1 至 20，offset 应为 0 至 5000")
        with self.lock:
            tick = time.monotonic()
            if tick < self.retry_at:
                raise QueryError("查票暂缓，请稍后再试")
            try:
                with httpx.Client(
                    base_url=ROOT, timeout=6, transport=self.transport, trust_env=False
                ) as client:
                    if tick >= self.station_expiry:
                        self.load_stations(client)
                    origin, a = self.station(trip["origin"])
                    destination, b = self.station(trip["destination"])
                    key = (trip["date"], origin, destination)
                    self.cache = {
                        k: v for k, v in self.cache.items() if tick - v[0] < 60
                    }
                    if key not in self.cache:
                        if len(self.cache) >= 6:
                            raise QueryError("本分钟查询线路较多，请稍后再试")
                        rows = self.fetch(client, key)
                        self.cache[key] = (time.monotonic(), now, rows)
                        self.last_ok = now
                    _, at, rows = self.cache[key]
            except UpstreamError:
                self.retry_at = time.monotonic() + 900
                raise
            except QueryError:
                raise
            except (
                httpx.HTTPError,
                TypeError,
                KeyError,
                ValueError,
                AttributeError,
                IndexError,
            ):
                self.retry_at = time.monotonic() + 900
                raise QueryError(
                    "铁路查询暂不可用，暂停查询15分钟，请通过12306核实"
                ) from None
        matches = []
        excluded = 0
        for row, seats, bookable, meta in rows:
            if a and a != row["origin"] or b and b != row["destination"]:
                continue
            if trip["train"] in TYPES:
                if not row["train"].startswith(TYPES[trip["train"]]):
                    continue
            elif trip["train"] and row["train"] not in trip["train"].split(","):
                continue
            if (
                not trip["start"] <= row["departure"] <= trip["end"]
                or trip["date"] + " " + row["departure"] <= now
            ):
                continue
            dept = datetime.fromisoformat(trip["date"] + " " + row["departure"])
            hours, minutes = map(int, row["duration"].split(":"))
            arrival_date = (
                (dept + timedelta(hours=hours, minutes=minutes)).date().isoformat()
            )
            if detail:
                matches.append(
                    (row | {"arrival_date": arrival_date, "seats": seats}, meta)
                )
                continue
            current = seats.get(
                trip["seat"],
                {"remaining": "未提供", "price_yuan": None, "available": False},
            )
            if only_available and not current["available"]:
                continue
            if trip["max_price"]:
                if current["price_yuan"] is None:
                    excluded += 1
                    continue
                if current["price_yuan"] > trip["max_price"]:
                    continue
            matches.append(
                row | current | {"arrival_date": arrival_date, "bookable": bookable}
            )
        if detail:
            if not matches:
                raise QueryError(
                    "未查到指定车次，请确认日期、出发站和车次，已发车的车次不会显示"
                )
            if len(matches) != 1:
                raise QueryError("该车次有多个停靠组合，请在始发和到达站名后加“站”")
            result, meta = matches[0]
            stops, warning = self.extra.stops(result, meta, trip["date"])
            return result | {
                "date": trip["date"],
                "checked_at": at,
                "stops": stops,
                "stops_warning": warning,
                "note": "仅显示所乘区间，票价为成人参考价，卧铺随铺位变化，以铁路12306为准。",
            }

        def order(row):
            return (
                {
                    "price": row["price_yuan"] or float("inf"),
                    "departure": row["departure"],
                    "arrival": row["arrival_date"] + row["arrival"],
                    "duration": row["duration"],
                    "available": not row["available"],
                }[sort_by],
                row["departure"],
                row["train"],
            )

        matches.sort(key=order)
        return {
            "checked_at": at,
            "excluded_unpriced": excluded,
            "max_price": trip["max_price"],
            "sort_by": sort_by,
            "railway_url": ROOT
            + "leftTicket/init?"
            + urlencode(
                {
                    "linktypeid": "dc",
                    "fs": f"{self.names[origin]},{origin}",
                    "ts": f"{self.names[destination]},{destination}",
                    "date": trip["date"],
                    "flag": "N,N,Y",
                }
            ),
            "date": trip["date"],
            "seat": trip["seat"],
            "total": len(matches),
            "available": sum(r["available"] for r in matches),
            "trains": matches[offset : offset + limit],
            "next_offset": offset + limit if len(matches) > offset + limit else None,
            "note": "成人参考价，卧铺随铺位变化。按预算筛选时剔除价格不明的车次。余票最多缓存60秒，未预订，以铁路12306为准。",
        }
