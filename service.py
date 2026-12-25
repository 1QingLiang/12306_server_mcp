import asyncio
import json
import logging
import os
import re
import secrets
import sqlite3
import time
from contextlib import asynccontextmanager, closing, contextmanager, suppress
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Literal

from mcp.server.fastmcp import FastMCP
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse

from webui import PAGE

import account
from notify import (
    channel_status,
    confirmed_order,
    read_channels,
    save_channels,
    test_channel,
    waitlist_tip,
)
from order import OrderError, OrderFlow, pending_orders as list_pending_orders
from rail import QueryError, Rail, days_left, validate
from details import SEATS

db = os.getenv("DB_PATH", "tasks.db")


def now():
    return datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H:%M")


logging.getLogger("httpx").setLevel(logging.WARNING)
rail = Rail()
account_store = account.AccountStore(db)
qr_login = account.QrLogin(account_store)
order_flow = OrderFlow(account_store, rail)


def after(minutes):
    return (datetime.fromisoformat(now()) + timedelta(minutes=minutes)).strftime(
        "%Y-%m-%d %H:%M"
    )


def hook_file():
    return os.getenv("HOOK_FILE", str(Path(db).with_name("hooks.json")))


def notify_status():
    file = hook_file()
    raw = read_channels(file)
    return {
        "channels": {
            "dingtalk": raw.get("dingtalk"),
            "feishu": raw.get("feishu"),
        },
        "status": channel_status(file),
    }


def notify_save(payload):
    cleaned = save_channels(hook_file(), payload or {})
    return {"saved": list(cleaned), "status": channel_status(hook_file())}


def notify_test(channel):
    try:
        return test_channel(hook_file(), channel)
    except OSError as exc:
        raise ValueError("测试消息发送失败：" + (str(exc) or "渠道无响应")) from None


def clean_fire(value):
    """把 2026-12-25T13:30 / 2026-12-25 13:30:00 统一成 YYYY-MM-DD HH:MM；空串返回空串。"""
    text = (value or "").strip().replace("T", " ")
    if not text:
        return ""
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            return datetime.strptime(text, fmt).strftime("%Y-%m-%d %H:%M")
        except ValueError:
            continue
    raise ValueError("定时开枪时间格式应为 YYYY-MM-DD HH:MM")


@contextmanager
def transaction():
    with closing(sqlite3.connect(db)) as con, con:
        con.row_factory = sqlite3.Row
        con.execute("BEGIN IMMEDIATE")
        con.execute("""CREATE TABLE IF NOT EXISTS tasks(
            id INTEGER PRIMARY KEY, origin TEXT, destination TEXT, date TEXT,
            start TEXT, end TEXT, seat TEXT, train TEXT, status TEXT DEFAULT '等待接入')""")
        con.execute("""CREATE TABLE IF NOT EXISTS monitors(
            id INTEGER PRIMARY KEY, revision INTEGER NOT NULL DEFAULT 0,
            due TEXT, latest TEXT, last_error TEXT, failures INTEGER DEFAULT 0)""")
        columns = {r["name"] for r in con.execute("PRAGMA table_info(tasks)")}
        for name, ddl in (
            ("max_price", "REAL NOT NULL DEFAULT 0"),
            ("auto_order", "INTEGER NOT NULL DEFAULT 0"),
            ("passengers", "TEXT NOT NULL DEFAULT ''"),
            ("order_result", "TEXT NOT NULL DEFAULT ''"),
            ("seat_pref", "TEXT NOT NULL DEFAULT ''"),
            ("fire_at", "TEXT NOT NULL DEFAULT ''"),
            ("fallback", "INTEGER NOT NULL DEFAULT 0"),
        ):
            if name not in columns:
                con.execute(f"ALTER TABLE tasks ADD COLUMN {name} {ddl}")
        today = now()
        con.execute(
            """UPDATE tasks SET status='已过期' WHERE status NOT IN ('已取消','已过期','已下单','需处理订单')
                       AND date||' '||end < ?""",
            (today,),
        )
        con.execute(
            """UPDATE tasks SET status='监控中' WHERE status='等待预售' AND date<=?""",
            (after(14 * 1440)[:10],),
        )
        con.execute(
            """UPDATE tasks SET status='监控中' WHERE status='等待起售'
            AND id IN (SELECT id FROM monitors WHERE due<=?)""",
            (today,),
        )
        con.execute(
            """UPDATE tasks SET status='监控中' WHERE status='等待开枪' AND fire_at<=?""",
            (today,),
        )
        yield con


def lookup(con, task_id, detail=True):
    row = con.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
    if not row:
        raise ValueError("任务不存在")
    result = dict(row)
    if result["status"] == "等待接入":
        result["status"] = "未启动"
    if result.get("order_result"):
        try:
            result["order_result"] = json.loads(result["order_result"])
        except ValueError:
            result.pop("order_result", None)
    else:
        result.pop("order_result", None)
    monitor = con.execute("SELECT * FROM monitors WHERE id=?", (task_id,)).fetchone()
    if monitor and result["status"] in ("监控中", "等待预售", "等待起售", "等待开枪"):
        result["next_check"] = monitor["due"]
        if monitor["last_error"]:
            result["last_error"] = monitor["last_error"]
        if monitor["latest"]:
            latest = json.loads(monitor["latest"])
            if not detail:
                latest.pop("trains", None)
                latest.pop("railway_url", None)
            result["latest"] = latest
    return result


def schedule(con, task_id, on):
    task = lookup(con, task_id)
    if task["status"] in ("已取消", "已过期", "已下单", "需处理订单"):
        raise ValueError("该任务已结束")
    if on and task["status"] in ("监控中", "等待预售", "等待起售", "等待开枪"):
        return task
    due = None
    state = "已暂停"
    if on:
        validate(task, now())
        fire = (task.get("fire_at") or "").strip()
        if fire and fire > now():
            state = "等待开枪"
            due = fire
        elif days_left(task["date"], now()) >= 15:
            state = "等待预售"
            due = (datetime.fromisoformat(task["date"]) - timedelta(days=14)).strftime(
                "%Y-%m-%d 00:00"
            )
        else:
            state = "监控中"
            due = now()
    con.execute("UPDATE tasks SET status=? WHERE id=?", (state, task_id))
    con.execute(
        """INSERT INTO monitors(id,due) VALUES(?,?)
        ON CONFLICT(id) DO UPDATE SET due=excluded.due,revision=revision+1,latest=NULL,last_error=NULL,failures=0""",
        (task_id, due),
    )
    return lookup(con, task_id)


def auto_order(task, snapshot):
    """自动抢票：命中可订车次时用已绑定账号立即下单；未命中返回 None。

    fallback=1（兜底）时：所选席别无票 → 按价格从低到高自动改买同车次其它有票席别
    （不指定座位/铺位，即“随机出票”）；所有席别都无票 → 返回 blocked，任务转“需处理订单”，
    提示去 12306 手动候补。
    """
    names = [
        x.strip()
        for x in (task.get("passengers") or "").replace("，", ",").split(",")
        if x.strip()
    ]
    seat = task["seat"]
    pref = task.get("seat_pref") or ""

    def live(rows):
        return [
            t for t in rows if t.get("available") and t.get("bookable") is not False
        ]

    plan = [(seat, pref, t) for t in live(snapshot.get("trains") or [])[:2]]
    if not plan and task.get("fallback"):
        alt = []
        probed = 0
        for other in SEATS:
            if other in (seat, "无座"):
                continue
            try:
                rows = rail.search(dict(task, seat=other), now(), limit=5).get("trains") or []
            except Exception:  # noqa: BLE001
                continue
            probed += 1
            for t in live(rows):
                alt.append((t.get("price_yuan") or 0, other, t))
        alt.sort(key=lambda x: x[0])
        seen = {}
        for _price, other, t in alt:
            seen.setdefault(other, t)
        plan = [(other, "", t) for other, t in seen.items()][:3]
        if not plan and not probed:
            return None
    if not plan:
        if task.get("fallback"):
            return {
                "state": "blocked",
                "reason": "no_tickets",
                "message": "所选席别及其他席别全部无票（已按兜底规则试过随机席别）；请到铁路12306 马上提交候补订单并及时支付",
                "at": now(),
            }
        return None
    errors = []
    for use_seat, use_pref, cand in plan:
        try:
            preview = order_flow.prepare(
                task["origin"],
                task["destination"],
                task["date"],
                cand["train"],
                use_seat,
                names or None,
                task.get("max_price") or 0,
                use_pref,
            )
            result = order_flow.confirm(preview["confirm_token"])
            out = {
                "state": "ordered",
                "order_id": result.get("order_id"),
                "train": cand["train"],
                "seat": use_seat,
                "price": preview["summary"].get("unit_price"),
                "passengers": [
                    p.get("name") for p in preview["summary"].get("passengers") or []
                ],
                "at": now(),
            }
            if use_seat != seat:
                out["note"] = "原席别无票，已随机改买 " + use_seat
            return out
        except (OrderError, QueryError) as exc:
            text = str(exc)
            if (
                getattr(exc, "order_state", "") == "unknown"
                or "未完成订单" in text
                or "未处理的订单" in text
                or "订单结果未知" in text
                or "网络异常" in text
            ):
                return {
                    "state": "blocked",
                    "train": cand["train"],
                    "message": text[:300],
                    "at": now(),
                }
            errors.append(cand["train"] + " " + use_seat + ": " + text[:120])
        except Exception as exc:  # noqa: BLE001
            errors.append(cand["train"] + " " + use_seat + ": " + type(exc).__name__)
    return {"state": "failed", "message": "；".join(errors)[:300], "at": now()}

def run_due():
    with transaction() as con:
        row = con.execute(
            """SELECT t.*,m.revision,m.failures FROM tasks t JOIN monitors m ON t.id=m.id
            WHERE t.status='监控中' AND m.due<=? ORDER BY m.due,t.id LIMIT 1""",
            (now(),),
        ).fetchone()
        if not row:
            return False
        task = dict(row)
        con.execute("UPDATE monitors SET due=? WHERE id=?", (after(2), task["id"]))
    if days_left(task["date"], now()) == 14:
        try:
            exact = rail.exact_origin(task["origin"])
            sale = rail.sales(task["origin"], task["date"], now())
        except QueryError:
            sale = None
        if sale:
            release = sale["expected_release"] if exact else None
            release = release or sale["estimated_release_date"] + " " + min(
                sale["stations"].values()
            )
            if release > now():
                with transaction() as con:
                    args = (task["id"], task["revision"])
                    updated = con.execute(
                        """UPDATE tasks SET status='等待起售' WHERE id=? AND status='监控中'
                            AND EXISTS(SELECT 1 FROM monitors WHERE id=tasks.id AND revision=?)""",
                        args,
                    )
                    if updated.rowcount:
                        con.execute(
                            "UPDATE monitors SET due=?,last_error=NULL WHERE id=?",
                            (release, task["id"]),
                        )
                return True
    error = None
    latest = None
    failures = 0
    try:
        latest = json.dumps(rail.search(task, now(), limit=5), ensure_ascii=False)
    except QueryError as exc:
        error = str(exc)
        failures = min(task["failures"] + 1, 4)
    order_result = None
    if latest and task.get("auto_order"):
        try:
            order_result = auto_order(task, json.loads(latest))
        except Exception as exc:  # noqa: BLE001
            order_result = {"state": "failed", "message": type(exc).__name__, "at": now()}
    delay = min(15 * 2**failures, 180) if failures else (2 if task.get("auto_order") else 15)
    with transaction() as con:
        con.execute(
            """UPDATE monitors SET latest=?,last_error=?,failures=?,due=?
            WHERE id=? AND revision=? AND EXISTS(SELECT 1 FROM tasks WHERE id=monitors.id AND status='监控中')""",
            (
                latest,
                error,
                failures,
                after(delay),
                task["id"],
                task["revision"],
            ),
        )
        if order_result is not None:
            con.execute(
                "UPDATE tasks SET order_result=? WHERE id=?",
                (json.dumps(order_result, ensure_ascii=False), task["id"]),
            )
            if order_result.get("state") in ("ordered", "blocked"):
                con.execute(
                    "UPDATE tasks SET status=? WHERE id=? AND status='监控中'",
                    (
                        "已下单" if order_result["state"] == "ordered" else "需处理订单",
                        task["id"],
                    ),
                )
    hook_file = os.getenv("HOOK_FILE", str(Path(db).with_name("hooks.json")))
    if order_result and order_result.get("state") == "ordered":
        try:
            confirmed_order(
                db,
                hook_file,
                order_id=str(order_result.get("order_id") or ""),
                status="reserved_unpaid",
                train=order_result.get("train", ""),
                date=task["date"],
                origin=task["origin"],
                destination=task["destination"],
                seat=order_result.get("seat") or task["seat"],
            )
        except Exception:  # noqa: BLE001
            pass
    elif (
        order_result
        and order_result.get("state") == "blocked"
        and order_result.get("reason") == "no_tickets"
    ):
        try:
            waitlist_tip(
                db,
                hook_file,
                ref="waitlist:%s:%s:%s" % (task["id"], task["date"], task["seat"]),
                train=order_result.get("train") or task.get("train") or "",
                date=task["date"],
                origin=task["origin"],
                destination=task["destination"],
                seat=task["seat"],
            )
        except Exception:  # noqa: BLE001
            pass
    return True


async def worker():
    while True:
        try:
            await asyncio.to_thread(run_due)
        except Exception as exc:  # noqa: BLE001 - keep scheduler alive, never log private task data
            logging.getLogger(__name__).error("任务调度异常 %s", type(exc).__name__)
        await asyncio.sleep(15)


@asynccontextmanager
async def lifespan():
    background = asyncio.create_task(worker())
    try:
        yield {}
    finally:
        background.cancel()
        with suppress(asyncio.CancelledError):
            await background


mcp = FastMCP(
    "火车票助手",
    host="0.0.0.0",
    stateless_http=True,
    json_response=True,
)


@mcp.tool()
def official_login_guide(method: Literal["qr", "sms"] = "qr") -> dict[str, object]:
    """返回铁路12306官方登录链接，qr 扫码、sms 账号登录时的手机核验指引。务必展示原链接。不会发码或绑定账号，不要索取密码、验证码。"""
    guide = (
        "打开官网选择扫码登录，用已登录的铁路12306 App 扫描官网显示的二维码并确认。只有一部手机时可直接在铁路12306 App 内登录购票。"
        if method == "qr"
        else "打开官网选择账号登录。若官网提示手机核验，请按页面要求获取并在官网输入短信验证码。能否使用短信由12306决定，切勿向小爱或他人提供验证码。"
    )
    return {
        "url": "https://kyfw.12306.cn/otn/resources/login.html",
        "method": method,
        "guide": guide,
        "code_sent": False,
        "cloud_bound": False,
        "ordering": False,
        "scope": "登录仅在你使用的官网或App生效。请在该处确认订单并支付。",
    }


@mcp.tool()
def service_status() -> dict[str, object]:
    """查询公开查票服务、最近成功时间与购票能力。"""
    account_info = account_store.load()
    return {
        "version": "0.5.0",
        "connected": rail.last_ok is not None and time.monotonic() >= rail.retry_at,
        "last_success": rail.last_ok,
        "beijing_time": now(),
        "ordering": True,
        "bound": bool(account_info),
        "account": (
            {"username": account_info["username"], "name": account_info["name"]}
            if account_info
            else None
        ),
        "webhook_config": channel_status(
            os.getenv("HOOK_FILE", str(Path(db).with_name("hooks.json")))
        ),
        "monitor_minutes": 15,
        "message": "支持公开余票查询、监控和扫码绑定后的 12306 下单；监控任务可开启“自动抢票”（auto_order）。不下候补，不代付。",
    }


@mcp.tool()
async def query_trains(
    origin: str,
    destination: str,
    date: str,
    seat: str = "二等座",
    start: str = "00:00",
    end: str = "23:59",
    train: str = "",
    only_available: bool = False,
    max_price: float = 0,
    sort_by: str = "available",
    offset: int = 0,
    limit: int = 10,
) -> dict[str, object]:
    """按北京时间查询铁路12306公开成人余票，日期 YYYY-MM-DD，出发时间 HH:MM。城市含同城站，train可填车次或高铁(G)、动车(D)、城际(C)。精确站名加“站”。max_price为单人成人票上限（元，0不限）。sort_by可用available有票优先、price低价、departure早发、arrival早到、duration耗时短。最多20条，next_offset可翻页。无预订功能。"""
    return await asyncio.to_thread(
        rail.search, locals(), now(), offset, limit, only_available
    )


@mcp.tool()
async def train_details(
    origin: str, destination: str, date: str, train: str
) -> dict[str, object]:
    """查具体车次（如G1102）在乘车区间内的时刻、经停站、各席别余票和成人参考票价。日期为乘车日 YYYY-MM-DD。"""
    return await asyncio.to_thread(rail.details, locals(), now())


@mcp.tool()
async def sale_time(station: str, date: str) -> dict[str, object]:
    """查询出发站及同城各站的起售时刻，并按乘车日期 YYYY-MM-DD 推算开售日期。"""
    return await asyncio.to_thread(rail.sales, station, date, now())


def matching_task(con, trip, skip=0):
    return con.execute(
        """SELECT id FROM tasks WHERE status NOT IN ('已过期','已取消')
        AND (origin,destination,date,start,end,seat,train,max_price)=(:origin,:destination,:date,:start,:end,:seat,:train,:max_price)
        AND id!=:skip""",
        trip | {"skip": skip},
    ).fetchone()


@mcp.tool()
def update_task(
    task_id: int,
    origin: str | None = None,
    destination: str | None = None,
    date: str | None = None,
    start: str | None = None,
    end: str | None = None,
    seat: str | None = None,
    train: str | None = None,
    max_price: float | None = None,
    auto_order: bool | None = None,
    passengers: str | None = None,
    seat_pref: str | None = None,
    fire_at: str | None = None,
    fallback: bool | None = None,
) -> dict[str, object]:
    """按编号修改行程，仅传需要改动的字段。max_price 为单人参考价上限（元，0取消上限）。train 传空字符串取消车次限制（可逗号分隔多个）。auto_order 开/关自动抢票，passengers 改乘车人（逗号分隔，空=本人），seat_pref 改选座偏好（靠窗/过道/中间/下铺/中铺/上铺，空=随机）。已暂停任务保持暂停。"""
    edits = {k: v for k, v in locals().items() if k != "task_id" and v is not None}
    if not edits:
        raise ValueError("请指定要修改的条件")
    with transaction() as con:
        original = lookup(con, task_id)
        if original["status"] in ("已过期", "已取消", "已下单", "需处理订单"):
            raise ValueError("该任务已结束")
        auto = edits.pop("auto_order", None)
        pax = edits.pop("passengers", None)
        pref = edits.pop("seat_pref", None)
        fire = edits.pop("fire_at", None)
        if fire is not None:
            fire = clean_fire(fire)
        fb = edits.pop("fallback", None)
        trip = validate(original | edits, now())
        if matching_task(con, trip, task_id):
            raise ValueError("已有相同条件的行程")
        if (
            all(original[k] == v for k, v in trip.items())
            and auto is None
            and pax is None
            and pref is None
            and fire is None
            and fb is None
        ):
            return original
        active = original["status"] in ("监控中", "等待预售", "等待起售")
        con.execute(
            """UPDATE tasks SET origin=:origin,destination=:destination,date=:date,start=:start,
        end=:end,seat=:seat,train=:train,max_price=:max_price,status='已暂停' WHERE id=:id""",
            trip | {"id": task_id},
        )
        if auto is not None:
            con.execute("UPDATE tasks SET auto_order=? WHERE id=?", (1 if auto else 0, task_id))
        if pax is not None:
            con.execute("UPDATE tasks SET passengers=? WHERE id=?", (pax.strip(), task_id))
        if pref is not None:
            con.execute("UPDATE tasks SET seat_pref=? WHERE id=?", (pref.strip(), task_id))
        if fire is not None:
            con.execute("UPDATE tasks SET fire_at=? WHERE id=?", (fire, task_id))
        if fb is not None:
            con.execute(
                "UPDATE tasks SET fallback=? WHERE id=?", (1 if fb else 0, task_id)
            )
        return schedule(con, task_id, active)


@mcp.tool()
def create_task(
    origin: str,
    destination: str,
    date: str,
    seat: str,
    start: str = "00:00",
    end: str = "23:59",
    train: str = "",
    monitor: bool = True,
    max_price: float = 0,
    auto_order: bool = False,
    passengers: str = "",
    seat_pref: str = "",
    fire_at: str = "",
    fallback: bool = False,
) -> dict[str, object]:
    """创建余票监控（默认每15分钟查一次）。fallback=True 兜底：所选席别无票时自动改买同车次其它有票席别（随机席别/不指定座位），全部无票则任务转“需处理订单”并提示去 12306 手动候补。fire_at 定时开枪（YYYY-MM-DD HH:MM，到点才开始查票/抢票，状态“等待开枪”）。train 支持多个车次（逗号分隔）或 高铁/动车/城际。auto_order=True 时开启“自动抢票”：一旦查到符合条件的余票就自动用已绑定账号下单（需先扫码绑定；每2分钟查一次；成功则任务变为“已下单”并返回 order_id 待你到12306支付）。passengers 为逗号分隔的乘车人姓名，空=账号本人。seat_pref 选座偏好：靠窗/过道/中间（座位）或 下铺/中铺/上铺（卧铺），空=系统随机。max_price 为单人参考价上限（元，0不限）。monitor=false 仅保存。"""
    fire = clean_fire(fire_at)
    trip = validate(locals(), now())
    with transaction() as con:
        row = matching_task(con, trip)
        if row:
            existing = lookup(con, row["id"])
            auto = 1 if auto_order else int(existing.get("auto_order") or 0)
            pax = passengers.strip() or (existing.get("passengers") or "")
            pref = seat_pref.strip() or (existing.get("seat_pref") or "")
            when = fire or (existing.get("fire_at") or "")
            fb = 1 if fallback else int(existing.get("fallback") or 0)
            if (
                existing["status"] not in ("已过期", "已取消", "已下单", "需处理订单")
                and (
                    auto != int(existing.get("auto_order") or 0)
                    or pax != (existing.get("passengers") or "")
                    or pref != (existing.get("seat_pref") or "")
                    or when != (existing.get("fire_at") or "")
                    or fb != int(existing.get("fallback") or 0)
                )
            ):
                con.execute(
                    "UPDATE tasks SET auto_order=?, passengers=?, seat_pref=?, fire_at=?, fallback=? WHERE id=?",
                    (auto, pax, pref, when, fb, existing["id"]),
                )
                due = when if when and when > now() else now()
                if auto or when:
                    con.execute("UPDATE monitors SET due=? WHERE id=?", (due, existing["id"]))
                if when and when > now():
                    con.execute(
                        "UPDATE tasks SET status='等待开枪' WHERE id=? AND status='监控中'",
                        (existing["id"],),
                    )
            return lookup(con, row["id"])
        task_id = con.execute(
            """INSERT INTO tasks(origin,destination,date,start,end,seat,train,max_price,auto_order,passengers,seat_pref,fire_at,fallback)
            VALUES(:origin,:destination,:date,:start,:end,:seat,:train,:max_price,:auto_order,:passengers,:seat_pref,:fire_at,:fallback)""",
            trip | {
                "auto_order": 1 if auto_order else 0,
                "passengers": passengers.strip(),
                "seat_pref": seat_pref.strip(),
                "fire_at": fire,
                "fallback": 1 if fallback else 0,
            },
        ).lastrowid
        return schedule(con, task_id, monitor)


@mcp.tool()
def start_task(task_id: int) -> dict[str, object]:
    """启动或恢复已保存行程的余票监控（任务若已开启 auto_order 则查到票会自动下单）。"""
    with transaction() as con:
        return schedule(con, task_id, True)


@mcp.tool()
def pause_task(task_id: int) -> dict[str, object]:
    """暂停余票监控，保留行程。"""
    with transaction() as con:
        return schedule(con, task_id, False)


@mcp.tool()
def list_tasks() -> dict[str, object]:
    """列出尚未取消或过期的行程与余票监控摘要。"""
    with transaction() as con:
        return {
            "tasks": [
                lookup(con, row["id"], False)
                for row in con.execute(
                    "SELECT id FROM tasks WHERE status NOT IN ('已取消','已过期') ORDER BY date,start,id"
                )
            ]
        }


@mcp.tool()
def get_task(task_id: int) -> dict[str, object]:
    """查询监控状态与最近一次余票快照（最多5个车次），请说明查询时间。有余票不代表购票成功。"""
    with transaction() as con:
        return lookup(con, task_id)


@mcp.tool()
def cancel_task(task_id: int) -> dict[str, object]:
    """结束指定行程的监控，不能恢复。不会取消任何铁路订单。"""
    with transaction() as con:
        con.execute(
            "UPDATE tasks SET status='已取消' WHERE id=? AND status NOT IN ('已过期','已下单')",
            (task_id,),
        )
        return lookup(con, task_id)


@mcp.tool()
def account_login_start() -> dict[str, object]:
    """开始 12306 扫码绑定：返回 login_id、二维码图片（base64 PNG）与说明。请把二维码展示给用户，用已登录的铁路12306 App 扫码并确认。"""
    try:
        return qr_login.start()
    except account.AccountError as exc:
        raise ValueError(str(exc)) from None


@mcp.tool()
def account_login_poll(login_id: str) -> dict[str, object]:
    """轮询扫码绑定状态：waiting 等待扫码 / scanned 已扫待确认 / success 绑定成功 / expired 二维码失效 / error 失败。"""
    try:
        result = qr_login.poll(login_id)
    except account.AccountError as exc:
        raise ValueError(str(exc)) from None
    if result.get("state") == "success":
        result["bound"] = True
    return result


@mcp.tool()
def account_status() -> dict[str, object]:
    """查看 12306 账号绑定状态与登录是否仍有效（GET /otn/login/conf 的 is_login）。"""
    info = account_store.load()
    if not info:
        return {"bound": False, "valid": False, "message": "尚未绑定，请先 account_login_start 扫码。"}
    try:
        state = account.check_session(account_store)
    except account.AccountError as exc:
        return {
            "bound": True,
            "valid": False,
            "username": info["username"],
            "name": info["name"],
            "message": str(exc),
        }
    return state | {"updated_at": info.get("updated_at")}


@mcp.tool()
def account_logout() -> dict[str, object]:
    """解除 12306 账号绑定并删除服务器上保存的加密会话。"""
    account_store.clear()
    return {"bound": False, "message": "已解绑并删除本机会话。"}


@mcp.tool()
def account_pending_orders() -> dict[str, object]:
    """列出 12306 的未完成订单（需你到 12306 支付或取消）。"""
    try:
        return {"orders": list_pending_orders(account_store)}
    except OrderError as exc:
        raise ValueError(str(exc)) from None


@mcp.tool()
def account_passengers() -> dict[str, object]:
    """列出绑定账号在 12306 的常用联系人（姓名、类型、证件与手机号脱敏）。"""
    try:
        return order_flow.passengers()
    except OrderError as exc:
        raise ValueError(str(exc)) from None


@mcp.tool()
def order_prepare(
    origin: str,
    destination: str,
    date: str,
    train: str,
    seat: str = "二等座",
    passenger_names: list[str] | None = None,
    max_price: float = 0,
    seat_pref: str = "",
) -> dict[str, object]:
    """准备一笔 12306 订单（只读，不提交）：校验车次席别、取 secretStr、匹配乘客，返回完整摘要与 confirm_token。seat_pref 选座偏好：靠窗/过道/中间（座位），下铺/中铺/上铺（卧铺），空=随机。必须把摘要复述给用户并获确认后再 order_confirm。"""
    try:
        return order_flow.prepare(
            origin, destination, date, train, seat, passenger_names, max_price, seat_pref
        )
    except (OrderError, QueryError) as exc:
        raise ValueError(str(exc)) from None


@mcp.tool()
def order_confirm(confirm_token: str) -> dict[str, object]:
    """用 order_prepare 返回的 confirm_token 提交订单：12306 submitOrderRequest → initDc → checkOrderInfo → getQueueCount → confirmSingleForQueue → queryOrderWaitTime。同一 token 只能提交一次。成功即待支付，请到铁路12306支付。"""
    try:
        result = order_flow.confirm(confirm_token)
    except OrderError as exc:
        raise ValueError(str(exc)) from None
    summary = result.get("summary") or {}
    if result.get("state") == "ordered" and summary:
        try:
            hook_file = os.getenv("HOOK_FILE", str(Path(db).with_name("hooks.json")))
            result["notified"] = confirmed_order(
                db,
                hook_file,
                order_id=result["order_id"],
                status="reserved_unpaid",
                train=summary.get("train", ""),
                date=summary.get("date", ""),
                origin=summary.get("origin", ""),
                destination=summary.get("destination", ""),
                seat=summary.get("seat", ""),
            )
        except Exception:  # noqa: BLE001 - 通知失败不影响下单结果
            result["notified"] = {}
    return result




async def web_api(scope, receive, send):
    """Web 控制台的 JSON API（复用上面的工具函数）。"""
    req = Request(scope, receive)
    rel = scope["path"][len("/railway/api/"):].strip("/")
    parts = rel.split("/")
    payload = {}
    if req.method in ("POST", "PUT"):
        try:
            data = await req.json()
        except Exception:  # noqa: BLE001
            data = None
        if isinstance(data, dict):
            payload = data
    try:
        if rel == "status":
            data = service_status()
        elif rel == "notify" and req.method == "GET":
            data = notify_status()
        elif rel == "notify" and req.method == "POST":
            data = await asyncio.to_thread(notify_save, payload)
        elif rel == "notify/test" and req.method == "POST":
            data = await asyncio.to_thread(notify_test, payload.get("channel", ""))
        elif rel == "account/status":
            data = await asyncio.to_thread(account_status)
        elif rel == "account/passengers":
            data = await asyncio.to_thread(account_passengers)
        elif rel == "account/pending_orders":
            data = await asyncio.to_thread(account_pending_orders)
        elif rel == "account/login/start":
            data = await asyncio.to_thread(account_login_start)
        elif rel == "account/login/poll":
            data = await asyncio.to_thread(account_login_poll, payload.get("login_id", ""))
        elif rel == "account/logout":
            data = await asyncio.to_thread(account_logout)
        elif rel == "trains/query":
            data = await query_trains(**payload)
        elif rel == "trains/details":
            data = await train_details(**payload)
        elif rel == "trains/sale_time":
            data = await sale_time(**payload)
        elif rel == "tasks" and req.method == "GET":
            data = await asyncio.to_thread(list_tasks)
        elif rel == "tasks" and req.method == "POST":
            data = await asyncio.to_thread(create_task, **payload)
        elif parts[0] == "tasks" and len(parts) == 2 and req.method == "GET":
            data = await asyncio.to_thread(get_task, int(parts[1]))
        elif parts[0] == "tasks" and len(parts) == 3 and parts[2] in ("start", "pause", "cancel"):
            fn = {"start": start_task, "pause": pause_task, "cancel": cancel_task}[parts[2]]
            data = await asyncio.to_thread(fn, int(parts[1]))
        elif parts[0] == "tasks" and len(parts) == 3 and parts[2] == "update":
            data = await asyncio.to_thread(update_task, int(parts[1]), **payload)
        elif rel == "orders/prepare":
            data = await asyncio.to_thread(order_prepare, **payload)
        elif rel == "orders/confirm":
            data = await asyncio.to_thread(order_confirm, payload.get("confirm_token", ""))
        else:
            return await JSONResponse({"error": "not found"}, status_code=404)(scope, receive, send)
    except (ValueError, TypeError, KeyError) as exc:
        return await JSONResponse({"error": str(exc)}, status_code=400)(scope, receive, send)
    except Exception as exc:  # noqa: BLE001
        return await JSONResponse(
            {"error": "服务内部错误: " + type(exc).__name__}, status_code=500
        )(scope, receive, send)
    return await JSONResponse(data)(scope, receive, send)


server = mcp.streamable_http_app()


async def app(scope, receive, send):
    if scope["type"] == "lifespan":
        async with lifespan():
            return await server(scope, receive, send)
    if scope["type"] == "http":
        path = scope.get("path", "")
        # 单页 Web 控制台
        if path in ("/railway", "/railway/") and scope.get("method") == "GET":
            return await HTMLResponse(PAGE)(scope, receive, send)
        if path.startswith("/railway/api/"):
            return await web_api(scope, receive, send)
    await server(scope, receive, send)
