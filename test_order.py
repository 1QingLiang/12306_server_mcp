import os
import tempfile
import unittest

import httpx

from account import AccountStore
from order import OrderError, OrderFlow

ROW = "|".join([
    "sec%2Bret", "预订", "TNO1", "G1", "BJP", "AOH", "BJP", "AOH",
    "07:00", "11:00", "04:00", "Y", "1234", "20270103", "seat", "loc",
    "01", "02", "", "", "", "", "", "", "", "", "",
    "", "", "", "", "", "", "O", "O", "O", "O", "O", "O", "O", "O", "O", "O",
    "O", "", "", "", "", "",
])
# 保证至少 40 个字段
ROW = ROW + "|" * (45 - ROW.count("|") - 1)


def handler(request):
    path = request.url.path
    if path == "/otn/login/conf":
        return httpx.Response(200, json={"data": {"is_login": "Y", "user_name": "u1", "name": "张三"}})
    if path.endswith("/otn/leftTicket/init"):
        return httpx.Response(200, text="var CLeftTicketUrl = 'leftTicket/queryG';")
    if path.endswith("leftTicket/queryG"):
        return httpx.Response(200, json={"status": True, "data": {"result": [ROW]}})
    if path.endswith("getPassengerDTOs"):
        return httpx.Response(200, json={"status": True, "data": {"normal_passengers": [
            {"passenger_name": "张三", "passenger_id_type_code": "1",
             "passenger_id_no": "1101***********234", "mobile_no": "138****0000",
             "passenger_type": "1", "passenger_type_name": "成人",
             "allEncStr": "ENC", "isUserSelf": "Y"},
        ]}})
    if path.endswith("submitOrderRequest"):
        return httpx.Response(200, json={"status": True, "data": "0"})
    if path.endswith("confirmPassenger/initDc"):
        return httpx.Response(200, text=(
            "var globalRepeatSubmitToken = 'TOKEN1';\n"
            'var ticketInfoForPassengerForm = {"leftTicketStr":"LT","key_check_isChange":"KC","train_location":"TL"};'
        ))
    if path.endswith("checkOrderInfo"):
        return httpx.Response(200, json={"status": True, "data": {"submitStatus": True}})
    if path.endswith("getQueueCount"):
        return httpx.Response(200, json={"status": True, "data": {"count": "3"}})
    if path.endswith("confirmSingleForQueue"):
        return httpx.Response(200, json={"status": True, "data": {"submitStatus": True}})
    if path.endswith("queryOrderWaitTime"):
        return httpx.Response(200, json={"status": True, "data": {"waitTime": -1, "orderId": "ED999"}})
    if path.endswith("resultOrderForDcQueue"):
        return httpx.Response(200, json={"status": True, "data": True})
    raise AssertionError("unexpected " + path)


class FakeRail:
    codes = {"北京": "BJP", "上海虹桥": "AOH"}
    names = {"BJP": "北京", "AOH": "上海虹桥"}

    def station(self, value):
        return self.codes[value], None

    def details(self, raw, now):
        return {"seats": {"二等座": {"price_yuan": 553.0, "available": True}}}


class OrderTest(unittest.TestCase):
    def test_prepare_confirm_and_no_duplicate(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = os.path.join(tmp, "t.db")
            store = AccountStore(db)
            store.save("u1", "张三", [{"name": "tk", "value": "T", "domain": "", "path": "/"}])
            flow = OrderFlow(store, FakeRail(), httpx.MockTransport(handler))
            preview = flow.prepare("北京", "上海虹桥", "2027-01-03", "G1", "二等座", ["张三"])
            token = preview["confirm_token"]
            self.assertEqual(preview["summary"]["train"], "G1")
            self.assertEqual(preview["summary"]["passengers"][0]["name"], "张三")
            result = flow.confirm(token)
            self.assertEqual(result["state"], "ordered")
            self.assertEqual(result["order_id"], "ED999")
            self.assertEqual(result["extra"]["submitted"], True)
            with self.assertRaises(OrderError):
                flow.confirm(token)  # 同一 token 只能提交一次

    def test_passengers_uses_normal_passengers_shape(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = AccountStore(os.path.join(tmp, "t.db"))
            store.save("u1", "张三", [{"name": "tk", "value": "T", "domain": "", "path": "/"}])
            flow = OrderFlow(store, FakeRail(), httpx.MockTransport(handler))
            got = flow.passengers()
            self.assertEqual(got["total"], 1)
            self.assertEqual(got["passengers"][0]["name"], "张三")
            self.assertEqual(got["passengers"][0]["id_masked"], "1101***********234")

    def test_prepare_rejects_unavailable_or_unknown(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = AccountStore(os.path.join(tmp, "t.db"))
            store.save("u1", "张三", [{"name": "tk", "value": "T", "domain": "", "path": "/"}])
            flow = OrderFlow(store, FakeRail(), httpx.MockTransport(handler))
            with self.assertRaises(OrderError):
                flow.prepare("北京", "上海虹桥", "2027-01-03", "G1", "一等座", ["张三"])
            with self.assertRaises(OrderError):
                flow.prepare("北京", "上海虹桥", "2027-01-03", "G1", "二等座", ["查无此人"])
            with self.assertRaises(OrderError):
                flow.confirm("nope")



    def test_passengers_retries_when_fresh_login_not_synced(self):
        import unittest.mock as mock
        state = {"n": 0}

        def handler2(request):
            path = request.url.path
            if path == "/otn/login/conf":
                return httpx.Response(200, json={"data": {"is_login": "Y"}})
            if path.endswith("getPassengerDTOs"):
                state["n"] += 1
                if state["n"] == 1:
                    return httpx.Response(200, json={"status": True, "data": {"noLogin": "true", "exMsg": "用户未登录", "normal_passengers": None}})
                return httpx.Response(200, json={"status": True, "data": {"normal_passengers": [
                    {"passenger_name": "张三", "passenger_id_type_code": "1",
                     "passenger_id_no": "1101***********234", "mobile_no": "138****0000",
                     "passenger_type": "1", "passenger_type_name": "成人",
                     "allEncStr": "ENC", "isUserSelf": "Y"}]}})
            raise AssertionError("unexpected " + path)

        with tempfile.TemporaryDirectory() as tmp:
            store = AccountStore(os.path.join(tmp, "t.db"))
            store.save("u1", "张三", [{"name": "tk", "value": "T", "domain": "", "path": "/"}])
            flow = OrderFlow(store, FakeRail(), httpx.MockTransport(handler2))
            with mock.patch("order.time.sleep"):
                got = flow.passengers()
            self.assertEqual(got["total"], 1)
            self.assertEqual(state["n"], 2)



    def test_js_object_literal_parse(self):
        from order import _js_object_after, _js_date
        text = r"var ticketInfoForPassengerForm={'a':null,'b':'x\u4E2D','c':true,'d':{'e':'\xA5'}};"
        got = _js_object_after(text, "ticketInfoForPassengerForm")
        self.assertIsNone(got["a"])
        self.assertEqual(got["b"], "x中")
        self.assertIs(got["c"], True)
        self.assertEqual(got["d"]["e"], "¥")
        self.assertEqual(_js_date(1799337600000), "Fri Jan 08 2027 00:00:00 GMT+0800 (中国标准时间)")

    def test_submit_accepts_data_zero(self):
        import unittest.mock as mock
        from order import OrderError

        def handler3(request):
            path = request.url.path
            if path == "/otn/login/conf":
                return httpx.Response(200, json={"data": {"is_login": "Y"}})
            if path.endswith("/otn/leftTicket/init"):
                return httpx.Response(200, text="var CLeftTicketUrl = 'leftTicket/queryG';")
            if path.endswith("leftTicket/queryG"):
                return httpx.Response(200, json={"status": True, "data": {"result": [ROW]}})
            if path.endswith("getPassengerDTOs"):
                return httpx.Response(200, json={"status": True, "data": {"normal_passengers": [
                    {"passenger_name": "张三", "passenger_id_type_code": "1",
                     "passenger_id_no": "1101***********234", "mobile_no": "138****0000",
                     "passenger_type": "1", "passenger_type_name": "成人",
                     "allEncStr": "ENC", "isUserSelf": "Y"}]}})
            if path.endswith("submitOrderRequest"):
                return httpx.Response(200, json={"status": True, "data": "0"})
            if path.endswith("initDc"):
                return httpx.Response(200, text="var globalRepeatSubmitToken = 'TOKEN1';\n"
                                     "var ticketInfoForPassengerForm = {'leftTicketStr':'LT','key_check_isChange':'KC','train_location':'TL'};\n"
                                     "var orderRequestDTO = {'train_no':'TNO1','station_train_code':'G1','from_station_telecode':'BJP','to_station_telecode':'AOH','train_date':{'time':1799337600000}};")
            if path.endswith("checkOrderInfo"):
                return httpx.Response(200, json={"status": True, "data": {"submitStatus": True}})
            if path.endswith("getQueueCount"):
                return httpx.Response(200, json={"status": True, "data": {"count": "3"}})
            if path.endswith("confirmSingleForQueue"):
                return httpx.Response(200, json={"status": True, "data": {"submitStatus": True}})
            if path.endswith("queryOrderWaitTime"):
                return httpx.Response(200, json={"status": True, "data": {"waitTime": -1, "orderId": "ED999"}})
            if path.endswith("resultOrderForDcQueue"):
                return httpx.Response(200, json={"status": True, "data": True})
            raise AssertionError("unexpected " + path)

        with tempfile.TemporaryDirectory() as tmp:
            store = AccountStore(os.path.join(tmp, "t.db"))
            store.save("u1", "张三", [{"name": "tk", "value": "T", "domain": "", "path": "/"}])
            flow = OrderFlow(store, FakeRail(), httpx.MockTransport(handler3))
            with mock.patch("order.time.sleep"):
                preview = flow.prepare("北京", "上海虹桥", "2027-01-03", "G1", "二等座", ["张三"])
                result = flow.confirm(preview["confirm_token"])
            self.assertEqual(result["state"], "ordered")
            self.assertEqual(result["order_id"], "ED999")


    def test_seat_choice_and_multi_train(self):
        from order import seat_choice
        from rail import validate
        self.assertEqual(seat_choice("二等座", "靠窗", 1), ("2A", "000", ""))
        self.assertEqual(seat_choice("二等座", "", 1), ("", "000", ""))
        self.assertEqual(seat_choice("硬卧", "下铺", 1), ("", "100", ""))
        self.assertEqual(seat_choice("硬卧", "上铺", 2), ("", "002", ""))
        self.assertEqual(seat_choice("二等座", "window", 1), ("2A", "000", ""))
        self.assertEqual(seat_choice("二等座", '{"choose":"2A2F","jy":"J"}', 2), ("2A2F", "000", "J"))
        self.assertEqual(seat_choice("硬卧", '{"detail":"100"}', 2), ("", "100", ""))
        trip = validate(
            {"origin": "上海", "destination": "北京", "date": "2026-12-25",
             "seat": "二等座", "train": "g1,g3,g1"},
            "2026-12-24 10:00",
        )
        self.assertEqual(trip["train"], "G1,G3")
        with self.assertRaises(Exception):
            validate(
                {"origin": "上海", "destination": "北京", "date": "2026-12-25",
                 "seat": "二等座", "train": "G1,xx"},
                "2026-12-24 10:00",
            )


if __name__ == "__main__":
    unittest.main()
