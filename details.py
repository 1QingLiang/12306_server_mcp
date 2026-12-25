"""Validated public fare, station release time and timetable data."""

import re
import time
from datetime import datetime, timedelta
from threading import Lock

import httpx


class QueryError(ValueError):
    pass


class UpstreamError(QueryError):
    pass


SALE_URL = "https://hzfw.12306.cn/zgzfw/wxcore/queryQssj"
STOPS_URL = "https://kyfw.12306.cn/otn/czxx/queryByTrainNo"
CLOCK = r"(?:[01]\d|2[0-3]):[0-5]\d"
SEATS = {
    "商务座": 32,
    "一等座": 31,
    "二等座": 30,
    "硬座": 29,
    "硬卧": 28,
    "无座": 26,
    "软卧": 23,
    "高级软卧": 21,
    "软座": 24,
    "动卧": 33,
    "一等卧": 23,
    "二等卧": 28,
}
CODES = {
    "9": "商务座",
    "M": "一等座",
    "O": "二等座",
    "1": "硬座",
    "3": "硬卧",
    "W": "无座",
    "4": "软卧",
    "6": "高级软卧",
    "2": "软座",
    "F": "动卧",
    "I": "一等卧",
    "J": "二等卧",
}


def seat_info(f):
    types = f[34][::2] if len(f) > 34 else ""
    encoded = f[39] if len(f) > 39 else ""
    prices = {}
    # Only trust a complete set of matching seat/price records. W shares a seated code.
    if types and len(encoded) == 10 * len(types) and len(f[34]) == 2 * len(types):
        for i, key in enumerate(types):
            record = encoded[i * 10 : (i + 1) * 10]
            if not re.fullmatch("[A-Z0-9][0-9]{9}", record):
                continue
            if key == "W":
                if record[0] != "W" and not (
                    record[0] in ("O", "1", "2")
                    and record[0] in types
                    and record[6] == "3"
                ):
                    continue
            elif record[0] != key:
                continue
            amount = int(record[1:6])
            if key in CODES and amount:
                prices[CODES[key]] = amount / 10
    result = {}
    for seat, index in SEATS.items():
        if (
            seat == "硬卧"
            and "J" in types
            or seat == "软卧"
            and "I" in types
            or seat == "一等卧"
            and "I" not in types
            or seat == "二等卧"
            and "J" not in types
        ):
            continue
        qty = f[index]
        if not qty and seat not in prices:
            continue
        display = (
            qty
            if qty in ("有", "无", "候补", "--") or re.fullmatch("[0-9]+", qty)
            else "未提供"
        )
        result[seat] = {
            "remaining": display,
            "price_yuan": prices.get(seat),
            "available": f[11] == "Y"
            and (qty == "有" or bool(re.fullmatch("[1-9][0-9]*", qty))),
        }
    return result


def timetable(rows, row):
    # Ticketing and timetable station numbers can differ for the same train.
    starts = [
        i
        for i, e in enumerate(rows)
        if e["station_name"] == row["origin"] and e["start_time"] == row["departure"]
    ]
    ends = [
        i
        for i, e in enumerate(rows)
        if e["station_name"] == row["destination"]
        and e["arrive_time"] == row["arrival"]
    ]
    if len(starts) != 1 or len(ends) != 1 or starts[0] >= ends[0]:
        raise ValueError
    selected = []
    for entry in rows[starts[0] : ends[0] + 1]:
        name = entry["station_name"]
        arrival = entry["arrive_time"]
        departure = entry["start_time"]
        if not re.fullmatch(
            r"[\u3400-\u9fffA-Za-z0-9·（）() -]{1,40}", name
        ) or not all(
            v == "----" or re.fullmatch(CLOCK, v) for v in (arrival, departure)
        ):
            raise ValueError
        wait = entry.get("stopover_time", "")
        selected.append(
            {
                "station": name,
                "arrival": arrival,
                "departure": departure,
                "stopover": wait if re.fullmatch(r"[0-9]{1,3}分钟", wait) else None,
            }
        )
    return selected


class PublicDetails:
    def __init__(self, transport):
        self.transport = transport
        self.guard = Lock()
        self.cache = {}
        self.blocked = {}
        self.recent = []

    def get(self, url, params):
        key = (url, tuple(sorted(params.items())))
        with self.guard:
            tick = time.monotonic()
            self.cache = {k: v for k, v in self.cache.items() if tick < v[0]}
            if key in self.cache:
                return self.cache[key][1]
            self.recent = [t for t in self.recent if tick - t < 60]
            if tick < self.blocked.get(url, 0) or len(self.recent) >= 6:
                raise QueryError("附加查询暂缓，请稍后再试")
            self.recent.append(tick)
            try:
                with httpx.Client(
                    transport=self.transport, trust_env=False, timeout=6
                ) as c:
                    body = c.get(url, params=params).raise_for_status().json()
                if body["status"] is not True:
                    raise ValueError
                data = body["data"] if url == SALE_URL else body["data"]["data"]
                if not isinstance(data, list):
                    raise TypeError
            except (httpx.HTTPError, KeyError, ValueError, TypeError):
                self.blocked[url] = time.monotonic() + 900
                raise QueryError("官方附加查询暂不可用，已暂停该类请求15分钟") from None
            self.cache[key] = (tick + 3600, data)
            return data

    def stops(self, row, meta, day):
        try:
            rows = self.get(
                STOPS_URL,
                {
                    "train_no": meta["no"],
                    "from_station_telecode": meta["origin"],
                    "to_station_telecode": meta["destination"],
                    "depart_date": day,
                },
            )
            return timetable(rows, row), None
        except QueryError as exc:
            return [], str(exc)
        except (KeyError, ValueError, TypeError):
            return [], "时刻表与所选区间不一致，请在12306核实"

    def sales(self, station, date, now):
        station = station.strip().removesuffix("站")
        if not re.fullmatch(r"[\u3400-\u9fff]{1,30}", station):
            raise QueryError("请提供中文站名")
        try:
            day = datetime.strptime(date, "%Y-%m-%d")
            if date != day.strftime("%Y-%m-%d") or date < now[:10]:
                raise ValueError
        except ValueError:
            raise QueryError("请提供今天或以后的乘车日期 YYYY-MM-DD") from None
        rows = self.get(SALE_URL, {"stationName": station})
        cities = {
            r["name"]: r["value"]
            for r in rows
            if isinstance(r, dict)
            and isinstance(r.get("name"), str)
            and re.fullmatch(r"[\u3400-\u9fff]{1,30}", r["name"])
            and isinstance(r.get("value"), str)
            and re.fullmatch(CLOCK, r["value"])
        }
        if not cities:
            raise QueryError("未找到车站起售时间，请改用具体车站名称")
        release = (day - timedelta(days=14)).strftime("%Y-%m-%d")
        expected = release + " " + cities[station] if station in cities else None
        return {
            "station": station,
            "date": date,
            "stations": cities,
            "estimated_release_date": release,
            "expected_release": expected,
            "in_window": release <= now[:10],
            "note": "按含当日15天预售期推算，北京时间。各站时间可能不同，临时调整以铁路公告为准，不代表已有票。",
        }
