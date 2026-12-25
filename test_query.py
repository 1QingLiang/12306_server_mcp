import unittest

import httpx

from rail import QueryError, Rail


def fake(request):
    path = request.url.path
    if path.endswith("/init"):
        return httpx.Response(200, text="var CLeftTicketUrl = 'leftTicket/queryG';")
    if path.endswith("station_name.js"):
        return httpx.Response(
            200,
            text="var station_names ='@a|上海|SHH|a|b|0|1|上海|||@a|上海虹桥|AOH|a|b|0|1|上海|||@a|北京|BJP|a|b|0|1|北京|||@a|北京南|VNP|a|b|0|1|北京|||';",
        )
    if path.endswith("queryQssj"):
        return httpx.Response(
            200,
            json={
                "status": True,
                "data": [
                    {"name": "上海", "value": "14:00"},
                    {"name": "上海虹桥", "value": "13:30"},
                ],
            },
        )
    if path.endswith("queryByTrainNo"):
        return httpx.Response(
            200,
            json={
                "status": True,
                "data": {
                    "data": [
                        {
                            "station_name": name,
                            "station_no": str(i).zfill(2),
                            "arrive_time": "14:30" if i == 4 else "10:00",
                            "start_time": "09:30" if i == 2 else "10:05",
                            "stopover_time": "5分钟",
                        }
                        for i, name in enumerate(
                            ["苏州", "上海虹桥", "济南西", "北京南", "其他"], 1
                        )
                    ]
                },
            },
        )
    assert path.endswith("leftTicket/queryG")
    rows = []
    for code, origin, seat, buy in [
        ("G1", "AOH", "有", "Y"),
        ("G2", "SHH", "无", "Y"),
        ("G3", "AOH", "3", "N"),
    ]:
        f = [""] * 40
        f[0] = "hidden"
        f[3] = code
        f[6:12] = [origin, "VNP", "09:30", "14:30", "05:00", buy]
        f[30] = seat
        f[2] = "internal"
        f[16:18] = ["02", "04"]
        f[34] = "O0W0"
        if code == "G2":
            f[9:11] = ["13:30", "04:00"]
        f[39] = {"G1": "O049950021O049953000", "G2": "O043000000O043003000", "G3": "?"}[
            code
        ]
        rows.append("|".join(f))
    return httpx.Response(200, json={"status": True, "data": {"result": rows}})


class Query(unittest.TestCase):
    def setUp(self):
        self.calls = []

        def track(req):
            self.calls.append(req.url.path)
            return fake(req)

        self.client = Rail(httpx.MockTransport(track))
        self.trip = {
            "origin": "上海",
            "destination": "北京",
            "date": "2026-12-25",
            "seat": "二等座",
        }

    def query(self, **kw):
        return self.client.search(self.trip | kw, "2026-12-24 09:00")

    def test_city(self):
        result = self.query()
        self.assertEqual(result["total"], 3)
        self.assertEqual(result["available"], 1)
        self.assertEqual(result["trains"][0]["origin"], "上海虹桥")
        self.assertNotIn("hidden", str(result))
        self.assertEqual(self.query(train="G1", start="10:00")["total"], 0)
        self.assertEqual(self.query(origin="上海站")["available"], 0)
        self.assertEqual(self.calls.count("/otn/leftTicket/queryG"), 1)

    def test_exact(self):
        self.assertEqual(
            self.query(origin="上海虹桥", destination="北京南")["total"], 2
        )
        self.assertEqual(self.query(origin="上海虹桥站", end="09:29")["total"], 0)
        self.assertEqual(self.query(origin="上海虹桥", train="G3")["available"], 0)

    def test_invalid(self):
        for kwargs in [
            {"date": "2099-01-01"},
            {"seat": "火星座"},
            {"origin": "未知"},
            {"start": "30:00"},
        ]:
            with self.assertRaises(QueryError):
                self.query(**kwargs)

    def test_failure_stops_retries(self):
        seen = []

        def reject(req):
            seen.append(1)
            return httpx.Response(429)

        self.client = Rail(httpx.MockTransport(reject))
        for _ in range(2):
            with self.assertRaises(QueryError):
                self.query()
        self.assertEqual(len(seen), 1)

    def test_wrong_station_does_not_block_others(self):
        with self.assertRaises(QueryError):
            self.query(origin="车次")
        self.assertEqual(self.query()["total"], 3)

    def test_railway_link(self):
        from urllib.parse import parse_qs, urlsplit

        url = urlsplit(self.query(origin="上海虹桥站")["railway_url"])
        self.assertEqual(url.hostname, "kyfw.12306.cn")
        params = parse_qs(url.query)
        self.assertEqual(params["fs"], ["上海虹桥,AOH"])
        self.assertEqual(params["date"], ["2026-12-25"])

    def test_train_types_and_pages(self):
        self.assertEqual(self.query(train="高铁")["total"], 3)
        self.assertEqual(self.query(train="动车")["total"], 0)
        page = self.client.search(self.trip, "2026-12-24 09:00", limit=1)
        self.assertEqual(page["next_offset"], 1)
        self.assertEqual(
            self.client.search(self.trip, "2026-12-24 09:00", only_available=True)[
                "total"
            ],
            1,
        )

    def test_price_and_sort(self):
        self.assertEqual(self.query(train="G1")["trains"][0]["price_yuan"], 499.5)
        self.assertEqual(self.query(max_price=490)["total"], 1)
        self.assertEqual(self.query(max_price=490)["available"], 0)
        self.assertEqual(self.query(max_price=490)["excluded_unpriced"], 1)
        self.assertEqual(self.query(sort_by="price")["trains"][0]["train"], "G2")
        self.assertEqual(self.query(sort_by="duration")["trains"][0]["train"], "G2")
        with self.assertRaises(QueryError):
            self.query(max_price=-5)

    def test_mixed_seat_and_overnight(self):
        def altered(req):
            res = fake(req)
            if req.url.path.endswith("queryG"):
                fields = res.json()["data"]["result"][0].split("|")
                fields[8:11] = ["18:42", "07:09", "12:27"]
                fields[23] = fields[28] = "有"
                fields[34] = "J0O0I0W0"
                fields[39] = "J051600021O036700021I069700021O036703000"
                return httpx.Response(
                    200, json={"status": True, "data": {"result": ["|".join(fields)]}}
                )
            return res

        self.client = Rail(httpx.MockTransport(altered))
        result = self.query(seat="二等卧")["trains"][0]
        self.assertEqual(result["price_yuan"], 516)
        self.assertEqual(result["arrival_date"], "2026-12-26")
        self.assertFalse(self.query(seat="硬卧")["available"])
        self.assertEqual(self.query(seat="一等卧")["trains"][0]["price_yuan"], 697)
        self.assertEqual(self.query(seat="无座")["trains"][0]["price_yuan"], 367)

    def test_stops(self):
        details = self.client.details(self.trip | {"train": "G1"}, "2026-12-24 09:00")
        self.assertEqual(
            [s["station"] for s in details["stops"]], ["上海虹桥", "济南西", "北京南"]
        )
        self.assertNotIn("internal", str(details))
        self.assertEqual(details["seats"]["二等座"]["price_yuan"], 499.5)
        with self.assertRaises(QueryError):
            self.client.details(self.trip | {"train": "高铁"}, "2026-12-24 09:00")

    def test_sale(self):
        info = self.client.sales("上海虹桥站", "2027-01-10", "2026-12-24 09:00")
        self.assertEqual(info["expected_release"], "2026-12-27 13:30")
        self.assertFalse(info["in_window"])
        self.assertEqual(len(info["stations"]), 2)
        self.client.sales("上海虹桥", "2027-01-10", "2026-12-24 09:00")
        self.assertEqual(self.calls.count("/zgzfw/wxcore/queryQssj"), 1)

    def test_public_stop_numbers_can_differ(self):
        from details import timetable

        data = [
            {
                "station_name": "深圳北",
                "station_no": "01",
                "arrive_time": "----",
                "start_time": "06:06",
            },
            {
                "station_name": "广州南",
                "station_no": "02",
                "arrive_time": "06:37",
                "start_time": "06:41",
            },
            {
                "station_name": "长沙南",
                "station_no": "06",
                "arrive_time": "09:27",
                "start_time": "09:31",
            },
            {
                "station_name": "岳阳东",
                "station_no": "07",
                "arrive_time": "10:04",
                "start_time": "10:09",
            },
        ]
        row = {
            "origin": "深圳北",
            "destination": "长沙南",
            "departure": "06:06",
            "arrival": "09:27",
        }
        self.assertEqual(len(timetable(data, row)), 3)
        with self.assertRaises(ValueError):
            timetable(data, row | {"arrival": "09:29"})

    def test_wrong_standing_fare_and_bad_clock(self):
        from details import seat_info
        from rail import decode

        fields = [""] * 40
        fields[34] = "O0W0"
        fields[39] = "O0499500219000100001"
        fields[26] = "有"
        self.assertIsNone(seat_info(fields)["无座"]["price_yuan"])
        fields[3] = "G123"
        fields[8:11] = ["09:99", "12:00", "03:01"]
        with self.assertRaises(QueryError):
            decode(
                {"status": True, "data": {"result": ["|".join(fields)]}}, {"": "上海"}
            )
