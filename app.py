"""拾光纪念日：单用户本地纪念日管理网站。"""

import calendar as calendar_module
import csv
import io
import json
import os
import random
import sqlite3
from datetime import date, datetime
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from flask import Flask, Response, abort, g, redirect, render_template, request, url_for

import db
from logic import dates
from logic import gift_engine
from logic import messages as message_logic
from logic import reminder

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

EVENT_TYPES = [
    ("birthday", "生日"),
    ("festival", "节日"),
    ("custom", "自定义"),
]
TYPE_LABELS = dict(EVENT_TYPES)

IMPORTANCE_OPTIONS = [
    ("high", "高"),
    ("mid", "中"),
    ("low", "低"),
]
IMPORTANCE_LABELS = dict(IMPORTANCE_OPTIONS)
IMPORTANCE_ORDER = {"high": 0, "mid": 1, "low": 2}

GIFT_CATEGORIES = ["阅读", "运动", "音乐", "美食", "数码", "生活"]
GIFT_STATUS_LABELS = {
    "wishlist": "心愿单",
    "purchased": "已购买",
    "gifted": "已赠送",
}
RELATION_CHOICES = ["父母", "恋人", "朋友", "家人", "自己", "同事", "其他"]

EVENT_EXPORT_FIELDS = [
    "id",
    "name",
    "month",
    "day",
    "full_date",
    "repeat_yearly",
    "type",
    "importance",
    "relation",
    "interests",
    "budget_min",
    "budget_max",
    "start_year",
    "note",
    "created_at",
]

IMPORT_ALIASES = {
    "id": "id",
    "编号": "id",
    "name": "name",
    "名称": "name",
    "纪念日名称": "name",
    "month": "month",
    "月份": "month",
    "月": "month",
    "day": "day",
    "日": "day",
    "日期号": "day",
    "full_date": "full_date",
    "完整日期": "full_date",
    "repeat_yearly": "repeat_yearly",
    "是否重复": "repeat_yearly",
    "重复": "repeat_yearly",
    "type": "type",
    "类型": "type",
    "importance": "importance",
    "重要度": "importance",
    "relation": "relation",
    "关联对象": "relation",
    "interests": "interests",
    "兴趣": "interests",
    "budget_min": "budget_min",
    "预算下限": "budget_min",
    "budget_max": "budget_max",
    "预算上限": "budget_max",
    "start_year": "start_year",
    "开始年份": "start_year",
    "note": "note",
    "备注": "note",
    "created_at": "created_at",
    "创建时间": "created_at",
}

TYPE_ALIASES = {
    "birthday": "birthday",
    "生日": "birthday",
    "festival": "festival",
    "节日": "festival",
    "custom": "custom",
    "自定义": "custom",
}
IMPORTANCE_ALIASES = {
    "high": "high",
    "高": "high",
    "mid": "mid",
    "中": "mid",
    "low": "low",
    "低": "low",
}


def create_app():
    app = Flask(__name__)
    app.config["DATABASE"] = os.environ.get(
        "ANNIVERSARY_DB", os.path.join(BASE_DIR, "anniversary.db")
    )
    app.config["MAX_CONTENT_LENGTH"] = 6 * 1024 * 1024
    db.init_app(app)

    register_filters(app)
    register_context(app)
    register_routes(app)
    register_error_handlers(app)
    return app


def now_text():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def register_filters(app):
    @app.template_filter("money")
    def money(value):
        try:
            return f"¥{int(value):,}"
        except (TypeError, ValueError):
            return "¥0"

    @app.template_filter("date_cn")
    def date_cn(value):
        return dates.date_label(value)

    @app.template_filter("weekday_cn")
    def weekday_cn(value):
        return dates.weekday_text(value)

    @app.template_filter("striptags_cn")
    def striptags_cn(value):
        return str(value or "").replace("\r\n", "\n")


# ---------------------------------------------------------------------------
# 查询与视图数据
# ---------------------------------------------------------------------------


def _event_or_404(event_id):
    event = db.get_db().execute("SELECT * FROM events WHERE id = ?", (event_id,)).fetchone()
    if event is None:
        abort(404)
    return event


def _gift_or_404(gift_id):
    gift = db.get_db().execute("SELECT * FROM gifts WHERE id = ?", (gift_id,)).fetchone()
    if gift is None:
        abort(404)
    return gift


def _load_task_status_map():
    rows = db.get_db().execute("SELECT event_id, task_key, done FROM task_status").fetchall()
    result = {}
    for row in rows:
        result.setdefault(int(row["event_id"]), {})[row["task_key"]] = bool(row["done"])
    return result


def _status_map_for_event(event_id):
    rows = db.get_db().execute(
        "SELECT task_key, done FROM task_status WHERE event_id = ?", (event_id,)
    ).fetchall()
    return {row["task_key"]: bool(row["done"]) for row in rows}


def _decorate_event(event, today, done_map=None):
    occurrence = dates.next_occurrence(event, today)
    remaining = (occurrence - today).days
    done_map = done_map or {}
    timeline = reminder.build_timeline(event, remaining, done_map)
    done_count, total_tasks, progress = reminder.progress_stats(timeline)

    return {
        "event": event,
        "occurrence": occurrence,
        "days_left": remaining,
        "countdown_text": dates.countdown_text(remaining),
        "meaning": dates.meaning_text(event, occurrence, today),
        "date_text": f"{occurrence.year}年{occurrence.month}月{occurrence.day}日",
        "weekday_text": dates.weekday_text(occurrence),
        "type_label": TYPE_LABELS.get(event["type"], event["type"]),
        "importance_label": IMPORTANCE_LABELS.get(event["importance"], event["importance"]),
        "timeline": timeline,
        "done_count": done_count,
        "total_tasks": total_tasks,
        "progress": progress,
        "prep_days": reminder.PREP_DAYS.get(event["importance"], 14),
        "is_today": remaining == 0,
    }


def _load_budget_alerts():
    rows = db.get_db().execute(
        """
        SELECT
            e.id AS event_id,
            e.name AS event_name,
            e.budget_min,
            e.budget_max,
            COUNT(eg.id) AS item_count,
            COALESCE(SUM(g.price_min), 0) AS total_min,
            COALESCE(SUM(g.price_max), 0) AS total_max
        FROM events e
        JOIN event_gifts eg ON eg.event_id = e.id
        JOIN gifts g ON g.id = eg.gift_id
        GROUP BY e.id
        ORDER BY e.id
        """
    ).fetchall()
    return [dict(row) for row in rows]


def _read_message_keys():
    rows = db.get_db().execute("SELECT event_id, message_key FROM message_read").fetchall()
    return {(int(row["event_id"]), row["message_key"]) for row in rows}


def _current_messages():
    """当前请求内只生成一次消息，供导航和页面共同使用。"""
    if not hasattr(g, "current_messages"):
        database = db.get_db()
        events = database.execute("SELECT * FROM events ORDER BY id").fetchall()
        g.current_messages = message_logic.generate_messages(
            events=events,
            today=date.today(),
            done_status_map=_load_task_status_map(),
            budget_alerts=_load_budget_alerts(),
            read_keys=_read_message_keys(),
        )
    return g.current_messages


def _event_wishlist(event_id):
    rows = db.get_db().execute(
        """
        SELECT
            eg.id AS event_gift_id,
            eg.status,
            eg.updated_at,
            g.*
        FROM event_gifts eg
        JOIN gifts g ON g.id = eg.gift_id
        WHERE eg.event_id = ?
        ORDER BY
            CASE eg.status
                WHEN 'wishlist' THEN 0
                WHEN 'purchased' THEN 1
                ELSE 2
            END,
            eg.updated_at DESC
        """,
        (event_id,),
    ).fetchall()
    return rows


def _wishlist_total(items):
    return (
        sum(int(item["price_min"]) for item in items),
        sum(int(item["price_max"]) for item in items),
    )


def _budget_level(total_min, total_max, budget_max):
    if total_min > budget_max:
        return "over"
    if total_max > budget_max:
        return "warn"
    return "ok"


def _safe_next(value, fallback):
    """只允许站内相对路径，防止开放重定向。"""
    if value and value.startswith("/") and not value.startswith("//") and "\\" not in value:
        return value
    return fallback


def _with_query(url, **params):
    parts = urlsplit(url)
    query = dict(parse_qsl(parts.query, keep_blank_values=True))
    query.update({key: value for key, value in params.items() if value is not None})
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), parts.fragment))


def _redirect_with_notice(target, notice=None, error=None):
    params = {}
    if notice:
        params["notice"] = notice
    if error:
        params["error"] = error
    return redirect(_with_query(target, **params))


# ---------------------------------------------------------------------------
# 全局模板上下文
# ---------------------------------------------------------------------------


def register_context(app):
    @app.context_processor
    def inject_layout_data():
        messages = _current_messages()
        today = date.today()
        return {
            "nav_messages": messages,
            "unread_count": message_logic.unread_count(messages),
            "today": today,
            "type_labels": TYPE_LABELS,
            "importance_labels": IMPORTANCE_LABELS,
            "gift_status_labels": GIFT_STATUS_LABELS,
            "relation_choices": RELATION_CHOICES,
            "gift_categories": GIFT_CATEGORIES,
            "holiday_templates": dates.holiday_templates(today.year),
        }


# ---------------------------------------------------------------------------
# 表单校验
# ---------------------------------------------------------------------------


def _event_default_values():
    return {
        "name": "",
        "type": "birthday",
        "importance": "mid",
        "date": date.today().isoformat(),
        "repeat_yearly": True,
        "start_year": "",
        "relation": "",
        "interests": "",
        "budget_min": "",
        "budget_max": "",
        "note": "",
    }


def _event_values_from_row(event):
    today = date.today()
    if bool(event["repeat_yearly"]):
        year = today.year
        if event["month"] == 2 and event["day"] == 29 and not calendar_module.isleap(year):
            year = 2024
        try:
            event_date = date(year, int(event["month"]), int(event["day"]))
        except ValueError:
            event_date = today
    else:
        event_date = dates.parse_full_date(event) or today

    return {
        "name": event["name"],
        "type": event["type"],
        "importance": event["importance"],
        "date": event_date.isoformat(),
        "repeat_yearly": bool(event["repeat_yearly"]),
        "start_year": "" if event["start_year"] is None else str(event["start_year"]),
        "relation": event["relation"] or "",
        "interests": event["interests"] or "",
        "budget_min": str(event["budget_min"]),
        "budget_max": str(event["budget_max"]),
        "note": event["note"] or "",
    }


def _event_values_from_form(form):
    return {
        "name": form.get("name", "").strip(),
        "type": form.get("type", "").strip(),
        "importance": form.get("importance", "").strip(),
        "date": form.get("date", "").strip(),
        "repeat_yearly": form.get("repeat_yearly", "") in {"on", "1", "true", "yes"},
        "start_year": form.get("start_year", "").strip(),
        "relation": form.get("relation", "").strip(),
        "interests": form.get("interests", "").strip(),
        "budget_min": form.get("budget_min", "").strip(),
        "budget_max": form.get("budget_max", "").strip(),
        "note": form.get("note", "").strip(),
    }


def _validate_event_form(form):
    values = _event_values_from_form(form)
    errors = {}

    if not values["name"]:
        errors["name"] = "请填写纪念日名称。"
    elif len(values["name"]) > 80:
        errors["name"] = "名称不能超过 80 个字符。"

    if values["type"] not in TYPE_LABELS:
        errors["type"] = "请选择有效的纪念日类型。"
    if values["importance"] not in IMPORTANCE_LABELS:
        errors["importance"] = "请选择有效的重要度。"

    parsed_date = None
    if not values["date"]:
        errors["date"] = "请选择日期。"
    else:
        try:
            parsed_date = datetime.strptime(values["date"], "%Y-%m-%d").date()
        except ValueError:
            errors["date"] = "日期格式不正确，请填写有效的公历日期。"

    budget_min = None
    budget_max = None
    if not values["budget_min"]:
        errors["budget_min"] = "请填写预算下限。"
    else:
        try:
            budget_min = int(values["budget_min"])
            if budget_min < 0:
                errors["budget_min"] = "预算不能为负数。"
        except ValueError:
            errors["budget_min"] = "预算下限必须是整数。"

    if not values["budget_max"]:
        errors["budget_max"] = "请填写预算上限。"
    else:
        try:
            budget_max = int(values["budget_max"])
            if budget_max < 0:
                errors["budget_max"] = "预算不能为负数。"
        except ValueError:
            errors["budget_max"] = "预算上限必须是整数。"

    if (
        budget_min is not None
        and budget_max is not None
        and budget_min >= 0
        and budget_max >= 0
        and budget_min > budget_max
    ):
        errors["budget_max"] = "预算上限不能小于下限。"

    start_year = None
    if values["repeat_yearly"] and values["start_year"]:
        try:
            start_year = int(values["start_year"])
            if start_year < 1900 or start_year > date.today().year:
                errors["start_year"] = "开始年份应在 1900 年到今年之间。"
        except ValueError:
            errors["start_year"] = "开始年份必须是整数。"

    if len(values["note"]) > 1000:
        errors["note"] = "备注不能超过 1000 个字符。"

    if errors:
        return None, errors, values

    if values["repeat_yearly"]:
        month = parsed_date.month
        day = parsed_date.day
        full_date = None
    else:
        month = parsed_date.month
        day = parsed_date.day
        full_date = parsed_date.isoformat()
        start_year = None

    data = {
        "name": values["name"],
        "month": month,
        "day": day,
        "full_date": full_date,
        "repeat_yearly": 1 if values["repeat_yearly"] else 0,
        "type": values["type"],
        "importance": values["importance"],
        "relation": values["relation"],
        "interests": ",".join(gift_engine.split_tags(values["interests"])),
        "budget_min": budget_min,
        "budget_max": budget_max,
        "start_year": start_year,
        "note": values["note"],
    }
    return data, errors, values


def _gift_default_values():
    return {
        "name": "",
        "category": GIFT_CATEGORIES[0],
        "description": "",
        "price_min": "",
        "price_max": "",
        "relations": "",
        "interests": "",
    }


def _gift_values_from_form(form):
    return {
        "name": form.get("name", "").strip(),
        "category": form.get("category", "").strip(),
        "description": form.get("description", "").strip(),
        "price_min": form.get("price_min", "").strip(),
        "price_max": form.get("price_max", "").strip(),
        "relations": form.get("relations", "").strip(),
        "interests": form.get("interests", "").strip(),
    }


def _validate_gift_form(form):
    values = _gift_values_from_form(form)
    errors = {}

    if not values["name"]:
        errors["name"] = "请填写礼物名称。"
    elif len(values["name"]) > 80:
        errors["name"] = "礼物名称不能超过 80 个字符。"

    if values["category"] not in GIFT_CATEGORIES:
        errors["category"] = "请选择有效的礼物类别。"
    if not values["description"]:
        errors["description"] = "请填写礼物描述。"
    elif len(values["description"]) > 500:
        errors["description"] = "礼物描述不能超过 500 个字符。"

    price_min = None
    price_max = None
    if not values["price_min"]:
        errors["price_min"] = "请填写价格下限。"
    else:
        try:
            price_min = int(values["price_min"])
            if price_min < 0:
                errors["price_min"] = "价格不能为负数。"
        except ValueError:
            errors["price_min"] = "价格下限必须是整数。"

    if not values["price_max"]:
        errors["price_max"] = "请填写价格上限。"
    else:
        try:
            price_max = int(values["price_max"])
            if price_max < 0:
                errors["price_max"] = "价格不能为负数。"
        except ValueError:
            errors["price_max"] = "价格上限必须是整数。"

    if (
        price_min is not None
        and price_max is not None
        and price_min >= 0
        and price_max >= 0
        and price_min > price_max
    ):
        errors["price_max"] = "价格上限不能小于下限。"

    if errors:
        return None, errors, values

    return (
        {
            "name": values["name"],
            "category": values["category"],
            "description": values["description"],
            "price_min": price_min,
            "price_max": price_max,
            "relations": ",".join(gift_engine.split_tags(values["relations"])),
            "interests": ",".join(gift_engine.split_tags(values["interests"])),
        },
        errors,
        values,
    )


# ---------------------------------------------------------------------------
# 路由
# ---------------------------------------------------------------------------


def register_routes(app):
    @app.get("/")
    def index():
        today = date.today()
        status_map = _load_task_status_map()
        events = db.get_db().execute("SELECT * FROM events").fetchall()
        views = [
            _decorate_event(event, today, status_map.get(int(event["id"]), {}))
            for event in events
        ]

        upcoming_views = [view for view in views if view["days_left"] >= 0]
        today_events = [view for view in views if view["days_left"] == 0]
        today_events.sort(key=lambda view: view["event"]["name"])
        next_event = (
            min(upcoming_views, key=lambda view: (view["days_left"], view["event"]["name"]))
            if upcoming_views
            else None
        )

        preparing = [
            view
            for view in upcoming_views
            if view["total_tasks"] > 0 and view["days_left"] <= view["prep_days"]
        ]
        preparing.sort(key=lambda view: (view["days_left"], view["event"]["name"]))

        soon_events = [
            view for view in upcoming_views if 1 <= view["days_left"] <= 7
        ]
        soon_events.sort(key=lambda view: (view["days_left"], view["event"]["name"]))

        today_tasks = []
        for view in upcoming_views:
            for node in view["timeline"]:
                if node["due_in"] <= 0 and not node["done"]:
                    today_tasks.append({"view": view, "node": node})
        today_tasks.sort(
            key=lambda item: (
                item["node"]["due_in"],
                item["view"]["days_left"],
                item["view"]["event"]["name"],
            )
        )
        due_today_tasks = [item for item in today_tasks if item["node"]["due_in"] == 0]

        all_views = sorted(
            views,
            key=lambda view: (
                view["days_left"] < 0,
                view["occurrence"].toordinal() if view["days_left"] >= 0 else -view["occurrence"].toordinal(),
                view["event"]["name"],
            ),
        )

        notify_enabled = bool(today_events or due_today_tasks)
        if today_events:
            notify_title = "今天有纪念日"
            notify_body = "、".join(view["event"]["name"] for view in today_events) + "，别忘了送上祝福。"
        elif due_today_tasks:
            notify_title = "今天有准备任务"
            notify_body = "、".join(
                f"{item['view']['event']['name']}：{item['node']['title']}"
                for item in due_today_tasks[:3]
            )
        else:
            notify_title = ""
            notify_body = ""

        return render_template(
            "index.html",
            today_events=today_events,
            next_event=next_event,
            preparing=preparing,
            soon_events=soon_events,
            today_tasks=today_tasks,
            all_views=all_views,
            notify_enabled=notify_enabled,
            notify_title=notify_title,
            notify_body=notify_body,
        )

    # ------------------------------ 纪念日 ------------------------------

    @app.get("/events")
    def events_page():
        return _render_events_page()

    def _render_events_page(import_result=None, status=200):
        today = date.today()
        query = request.args.get("q", "").strip()
        type_filter = request.args.get("type", "all").strip()
        sort_by = request.args.get("sort", "date").strip()
        if type_filter not in dict(EVENT_TYPES) and type_filter != "all":
            type_filter = "all"
        if sort_by not in {"date", "importance"}:
            sort_by = "date"

        status_map = _load_task_status_map()
        rows = db.get_db().execute("SELECT * FROM events ORDER BY id").fetchall()
        all_views = [
            _decorate_event(row, today, status_map.get(int(row["id"]), {}))
            for row in rows
        ]

        filtered = all_views
        if query:
            lowered = query.casefold()
            filtered = [
                view for view in filtered if lowered in view["event"]["name"].casefold()
            ]
        if type_filter != "all":
            filtered = [
                view for view in filtered if view["event"]["type"] == type_filter
            ]

        if sort_by == "importance":
            filtered = sorted(
                filtered,
                key=lambda view: (
                    IMPORTANCE_ORDER.get(view["event"]["importance"], 9),
                    view["days_left"] < 0,
                    view["occurrence"].toordinal()
                    if view["days_left"] >= 0
                    else -view["occurrence"].toordinal(),
                ),
            )
        else:
            filtered = sorted(
                filtered,
                key=lambda view: (
                    view["days_left"] < 0,
                    view["occurrence"].toordinal()
                    if view["days_left"] >= 0
                    else -view["occurrence"].toordinal(),
                    view["event"]["name"],
                ),
            )

        return (
            render_template(
                "events.html",
                views=filtered,
                all_count=len(all_views),
                has_any_events=bool(all_views),
                q=query,
                type_filter=type_filter,
                sort_by=sort_by,
                import_result=import_result,
            ),
            status,
        )

    @app.route("/events/new", methods=["GET", "POST"])
    def event_new():
        if request.method == "POST":
            data, errors, values = _validate_event_form(request.form)
            if errors:
                return (
                    render_template(
                        "event_form.html",
                        form_title="新增纪念日",
                        form_action=url_for("event_new"),
                        values=values,
                        errors=errors,
                        is_edit=False,
                    ),
                    400,
                )

            database = db.get_db()
            cursor = database.execute(
                """
                INSERT INTO events
                (name, month, day, full_date, repeat_yearly, type, importance,
                 relation, interests, budget_min, budget_max, start_year, note, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    data["name"],
                    data["month"],
                    data["day"],
                    data["full_date"],
                    data["repeat_yearly"],
                    data["type"],
                    data["importance"],
                    data["relation"],
                    data["interests"],
                    data["budget_min"],
                    data["budget_max"],
                    data["start_year"],
                    data["note"],
                    now_text(),
                ),
            )
            database.commit()
            return _redirect_with_notice(
                url_for("event_detail", event_id=cursor.lastrowid), notice="纪念日已创建。"
            )

        return render_template(
            "event_form.html",
            form_title="新增纪念日",
            form_action=url_for("event_new"),
            values=_event_default_values(),
            errors={},
            is_edit=False,
        )

    @app.get("/events/<int:event_id>")
    def event_detail(event_id):
        today = date.today()
        event = _event_or_404(event_id)
        status_map = _status_map_for_event(event_id)
        view = _decorate_event(event, today, status_map)
        wishlist = _event_wishlist(event_id)
        total_min, total_max = _wishlist_total(wishlist)
        budget_level = (
            _budget_level(total_min, total_max, int(event["budget_max"]))
            if wishlist
            else None
        )

        return render_template(
            "event_detail.html",
            event=event,
            view=view,
            wishlist=wishlist,
            total_min=total_min,
            total_max=total_max,
            budget_level=budget_level,
        )

    @app.route("/events/<int:event_id>/edit", methods=["GET", "POST"])
    def event_edit(event_id):
        event = _event_or_404(event_id)
        if request.method == "POST":
            data, errors, values = _validate_event_form(request.form)
            if errors:
                return (
                    render_template(
                        "event_form.html",
                        form_title="编辑纪念日",
                        form_action=url_for("event_edit", event_id=event_id),
                        values=values,
                        errors=errors,
                        is_edit=True,
                    ),
                    400,
                )

            database = db.get_db()
            database.execute(
                """
                UPDATE events SET
                    name = ?, month = ?, day = ?, full_date = ?, repeat_yearly = ?,
                    type = ?, importance = ?, relation = ?, interests = ?,
                    budget_min = ?, budget_max = ?, start_year = ?, note = ?
                WHERE id = ?
                """,
                (
                    data["name"],
                    data["month"],
                    data["day"],
                    data["full_date"],
                    data["repeat_yearly"],
                    data["type"],
                    data["importance"],
                    data["relation"],
                    data["interests"],
                    data["budget_min"],
                    data["budget_max"],
                    data["start_year"],
                    data["note"],
                    event_id,
                ),
            )
            database.commit()
            return _redirect_with_notice(
                url_for("event_detail", event_id=event_id), notice="纪念日已更新。"
            )

        return render_template(
            "event_form.html",
            form_title="编辑纪念日",
            form_action=url_for("event_edit", event_id=event_id),
            values=_event_values_from_row(event),
            errors={},
            is_edit=True,
        )

    @app.post("/events/<int:event_id>/delete")
    def event_delete(event_id):
        _event_or_404(event_id)
        database = db.get_db()
        database.execute("DELETE FROM events WHERE id = ?", (event_id,))
        database.commit()
        return _redirect_with_notice(url_for("events_page"), notice="纪念日已删除。")

    @app.post("/events/<int:event_id>/tasks/<task_key>/toggle")
    def toggle_task(event_id, task_key):
        event = _event_or_404(event_id)
        today = date.today()
        remaining = dates.days_left(event, today)
        if task_key not in reminder.valid_task_keys(event, remaining):
            abort(404)

        current = db.get_db().execute(
            "SELECT done FROM task_status WHERE event_id = ? AND task_key = ?",
            (event_id, task_key),
        ).fetchone()
        new_done = 0 if current and current["done"] else 1
        done_at = now_text() if new_done else None
        database = db.get_db()
        database.execute(
            """
            INSERT INTO task_status (event_id, task_key, done, done_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(event_id, task_key)
            DO UPDATE SET done = excluded.done, done_at = excluded.done_at
            """,
            (event_id, task_key, new_done, done_at),
        )
        database.commit()
        fallback = url_for("event_detail", event_id=event_id)
        target = _safe_next(request.form.get("next"), fallback)
        return _redirect_with_notice(
            target,
            notice="任务状态已更新。" if new_done else "任务已恢复为未完成。",
        )

    # ------------------------------ 节日模板 / 导入导出 ------------------------------

    @app.post("/holidays/add")
    def add_holiday_template():
        key = request.form.get("key", "").strip()
        importance = request.form.get("importance", "mid").strip()
        relation = request.form.get("relation", "").strip()
        template = next(
            (item for item in dates.holiday_templates(date.today().year) if item["key"] == key),
            None,
        )
        if template is None:
            return _redirect_with_notice(url_for("events_page"), error="未知的节日模板。")
        if importance not in IMPORTANCE_LABELS:
            return _redirect_with_notice(url_for("events_page"), error="请选择有效的重要度。")
        if not relation:
            return _redirect_with_notice(url_for("events_page"), error="请选择关联对象。")

        defaults = {
            "high": (500, 1500),
            "mid": (200, 500),
            "low": (100, 300),
        }
        budget_min, budget_max = defaults[importance]
        database = db.get_db()
        cursor = database.execute(
            """
            INSERT INTO events
            (name, month, day, full_date, repeat_yearly, type, importance,
             relation, interests, budget_min, budget_max, start_year, note, created_at)
            VALUES (?, ?, ?, NULL, 1, 'festival', ?, ?, '', ?, ?, NULL, ?, ?)
            """,
            (
                template["name"],
                template["month"],
                template["day"],
                importance,
                relation,
                budget_min,
                budget_max,
                f"由节日模板添加：{template['rule_label']}（{date.today().year} 年计算）。",
                now_text(),
            ),
        )
        database.commit()
        return _redirect_with_notice(
            url_for("event_detail", event_id=cursor.lastrowid),
            notice="公历节日已添加，可继续编辑预算与备注。",
        )

    @app.get("/export/json")
    def export_json():
        rows = db.get_db().execute(
            f"SELECT {', '.join(EVENT_EXPORT_FIELDS)} FROM events ORDER BY id"
        ).fetchall()
        payload = json.dumps([dict(row) for row in rows], ensure_ascii=False, indent=2)
        response = Response(payload, content_type="application/json; charset=utf-8")
        response.headers["Content-Disposition"] = "attachment; filename=events.json"
        return response

    @app.get("/export/csv")
    def export_csv():
        rows = db.get_db().execute(
            f"SELECT {', '.join(EVENT_EXPORT_FIELDS)} FROM events ORDER BY id"
        ).fetchall()
        output = io.StringIO()
        writer = csv.DictWriter(output, fieldnames=EVENT_EXPORT_FIELDS)
        writer.writeheader()
        for row in rows:
            writer.writerow(dict(row))
        response = Response(
            "﻿" + output.getvalue(), content_type="text/csv; charset=utf-8"
        )
        response.headers["Content-Disposition"] = "attachment; filename=events.csv"
        return response

    @app.post("/events/import")
    def import_events():
        result = {
            "success": 0,
            "failed": 0,
            "errors": [],
            "file_error": None,
        }
        upload = request.files.get("file")
        if upload is None or not upload.filename:
            result["file_error"] = "请选择要导入的 JSON 或 CSV 文件。"
            return _render_events_page(import_result=result)

        filename = upload.filename.lower()
        if not (filename.endswith(".json") or filename.endswith(".csv")):
            result["file_error"] = "仅支持 .json 或 .csv 文件。"
            return _render_events_page(import_result=result)

        try:
            raw = upload.read(6 * 1024 * 1024 + 1)
            if len(raw) > 6 * 1024 * 1024:
                raise ValueError("文件不能超过 6MB。")
            text = raw.decode("utf-8-sig")
            if filename.endswith(".json"):
                records = _parse_json_import(text)
            else:
                records = _parse_csv_import(text)
        except (ValueError, UnicodeDecodeError, json.JSONDecodeError, csv.Error) as exc:
            result["file_error"] = f"文件解析失败：{exc}"
            return _render_events_page(import_result=result)

        database = db.get_db()
        for index, record in enumerate(records, start=1):
            try:
                data = _normalize_import_record(record)
                database.execute(
                    """
                    INSERT INTO events
                    (name, month, day, full_date, repeat_yearly, type, importance,
                     relation, interests, budget_min, budget_max, start_year, note, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        data["name"],
                        data["month"],
                        data["day"],
                        data["full_date"],
                        data["repeat_yearly"],
                        data["type"],
                        data["importance"],
                        data["relation"],
                        data["interests"],
                        data["budget_min"],
                        data["budget_max"],
                        data["start_year"],
                        data["note"],
                        data["created_at"],
                    ),
                )
                result["success"] += 1
            except (ValueError, TypeError, sqlite3.Error) as exc:
                result["failed"] += 1
                if len(result["errors"]) < 10:
                    result["errors"].append(f"第 {index} 条：{exc}")
        database.commit()
        return _render_events_page(import_result=result)

    # ------------------------------ 日历 ------------------------------

    @app.get("/calendar")
    def calendar_view():
        today = date.today()
        year = today.year
        month = today.month
        calendar_error = None

        year_raw = request.args.get("year")
        month_raw = request.args.get("month")
        if year_raw is not None or month_raw is not None:
            try:
                year = int(year_raw)
                month = int(month_raw)
                if year < 1900 or year > 2100 or month < 1 or month > 12:
                    raise ValueError
            except (TypeError, ValueError):
                year = today.year
                month = today.month
                calendar_error = "月份参数无效，已显示当前月份。"

        events = db.get_db().execute("SELECT * FROM events ORDER BY name").fetchall()
        calendar_data = calendar_module.Calendar(firstweekday=6)
        month_matrix = calendar_data.monthdayscalendar(year, month)

        weeks = []
        month_event_count = 0
        for week in month_matrix:
            cells = []
            for day_number in week:
                if day_number == 0:
                    cells.append(None)
                    continue

                target = date(year, month, day_number)
                day_events = []
                for event in events:
                    if bool(event["repeat_yearly"]):
                        occurrence = dates.occurrence_in_year(event, year)
                    else:
                        occurrence = dates.parse_full_date(event)
                    if (
                        occurrence
                        and occurrence.year == year
                        and occurrence.month == month
                        and occurrence.day == day_number
                    ):
                        day_events.append(event)
                        month_event_count += 1
                day_events.sort(key=lambda row: row["name"])
                cells.append(
                    {
                        "day": day_number,
                        "date": target,
                        "events": day_events,
                        "is_today": target == today,
                    }
                )
            weeks.append(cells)

        if month == 1:
            prev_date = (year - 1, 12)
        else:
            prev_date = (year, month - 1)
        if month == 12:
            next_date = (year + 1, 1)
        else:
            next_date = (year, month + 1)
        prev_allowed = prev_date[0] >= 1900
        next_allowed = next_date[0] <= 2100

        return render_template(
            "calendar.html",
            year=year,
            month=month,
            month_label=f"{year}年{month}月",
            weeks=weeks,
            weekdays=["日", "一", "二", "三", "四", "五", "六"],
            calendar_error=calendar_error,
            month_event_count=month_event_count,
            prev_date=prev_date,
            next_date=next_date,
            prev_allowed=prev_allowed,
            next_allowed=next_allowed,
            is_current_month=(year == today.year and month == today.month),
        )

    # ------------------------------ 礼物 ------------------------------

    @app.route("/gifts", methods=["GET", "POST"])
    def gift_library():
        if request.method == "POST":
            data, errors, values = _validate_gift_form(request.form)
            if errors:
                return _render_gift_page(values=values, gift_errors=errors, status=400)
            database = db.get_db()
            database.execute(
                """
                INSERT INTO gifts
                (name, category, description, price_min, price_max, relations, interests)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    data["name"],
                    data["category"],
                    data["description"],
                    data["price_min"],
                    data["price_max"],
                    data["relations"],
                    data["interests"],
                ),
            )
            database.commit()
            return _redirect_with_notice(url_for("gift_library"), notice="礼物已加入礼物库。")

        return _render_gift_page()

    def _render_gift_page(values=None, gift_errors=None, status=200):
        today = date.today()
        database = db.get_db()
        gifts = database.execute(
            "SELECT * FROM gifts ORDER BY category, id"
        ).fetchall()
        event_rows = database.execute("SELECT * FROM events").fetchall()
        event_views = [_decorate_event(row, today) for row in event_rows]
        event_views.sort(
            key=lambda view: (
                view["days_left"] < 0,
                view["days_left"] if view["days_left"] >= 0 else 0,
                view["event"]["name"],
            )
        )
        return (
            render_template(
                "gifts.html",
                gifts=gifts,
                event_views=event_views,
                values=values or _gift_default_values(),
                gift_errors=gift_errors or {},
            ),
            status,
        )

    @app.post("/gifts/<int:gift_id>/delete")
    def gift_delete(gift_id):
        _gift_or_404(gift_id)
        database = db.get_db()
        database.execute("DELETE FROM gifts WHERE id = ?", (gift_id,))
        database.commit()
        return _redirect_with_notice(url_for("gift_library"), notice="礼物已删除。")

    @app.get("/events/<int:event_id>/recommend")
    def event_recommend(event_id):
        today = date.today()
        event = _event_or_404(event_id)
        view = _decorate_event(event, today, _status_map_for_event(event_id))

        database = db.get_db()
        gifts = database.execute("SELECT * FROM gifts ORDER BY id").fetchall()
        existing = database.execute(
            "SELECT gift_id, status FROM event_gifts WHERE event_id = ?",
            (event_id,),
        ).fetchall()
        existing_status = {int(row["gift_id"]): row["status"] for row in existing}
        excluded = {
            int(row["gift_id"])
            for row in existing
            if row["status"] in {"purchased", "gifted"}
        }

        recommendations = gift_engine.recommend_gifts(
            gifts,
            event,
            excluded_gift_ids=excluded,
            limit=5,
        )
        for item in recommendations:
            item["wish_status"] = existing_status.get(int(item["id"]))
            item["reason_text"] = " · ".join(item["reasons"])

        return render_template(
            "gift_recommend.html",
            event=event,
            view=view,
            recommendations=recommendations,
            has_gifts=bool(gifts),
            excluded_count=len(excluded),
        )

    @app.post("/event-gifts/add")
    def add_event_gift():
        try:
            event_id = int(request.form.get("event_id", ""))
            gift_id = int(request.form.get("gift_id", ""))
        except (TypeError, ValueError):
            abort(404)

        event = _event_or_404(event_id)
        _gift_or_404(gift_id)
        fallback = url_for("event_detail", event_id=event_id)
        target = _safe_next(request.form.get("next"), fallback)

        database = db.get_db()
        existing = database.execute(
            "SELECT id, status FROM event_gifts WHERE event_id = ? AND gift_id = ?",
            (event_id, gift_id),
        ).fetchone()
        if existing:
            return _redirect_with_notice(
                target, notice="这份礼物已经在心愿单中，无需重复添加。"
            )

        database.execute(
            """
            INSERT INTO event_gifts (event_id, gift_id, status, updated_at)
            VALUES (?, ?, 'wishlist', ?)
            """,
            (event_id, gift_id, now_text()),
        )
        database.commit()
        return _redirect_with_notice(target, notice="已加入心愿单。")

    @app.post("/event-gifts/<int:event_gift_id>/status")
    def update_event_gift_status(event_gift_id):
        database = db.get_db()
        row = database.execute(
            """
            SELECT eg.*, e.name AS event_name
            FROM event_gifts eg
            JOIN events e ON e.id = eg.event_id
            WHERE eg.id = ?
            """,
            (event_gift_id,),
        ).fetchone()
        if row is None:
            abort(404)

        new_status = request.form.get("status", "").strip()
        if new_status not in {"purchased", "gifted"}:
            return _redirect_with_notice(
                url_for("event_detail", event_id=row["event_id"]),
                error="无效的礼物状态。",
            )

        database.execute(
            "UPDATE event_gifts SET status = ?, updated_at = ? WHERE id = ?",
            (new_status, now_text(), event_gift_id),
        )
        database.commit()
        target = _safe_next(
            request.form.get("next"),
            url_for("event_detail", event_id=row["event_id"]),
        )
        return _redirect_with_notice(
            target, notice=f"已标记为「{GIFT_STATUS_LABELS[new_status]}」。"
        )

    # ------------------------------ 站内消息 ------------------------------

    @app.get("/messages")
    def messages_page():
        messages = _current_messages()
        return render_template(
            "messages.html",
            messages=messages,
            message_unread=message_logic.unread_count(messages),
        )

    @app.post("/messages/read-all")
    def messages_read_all():
        messages = _current_messages()
        database = db.get_db()
        read_at = now_text()
        for message in messages:
            database.execute(
                """
                INSERT INTO message_read (event_id, message_key, read_at)
                VALUES (?, ?, ?)
                ON CONFLICT(event_id, message_key) DO NOTHING
                """,
                (message["event_id"], message["key"], read_at),
            )
        database.commit()
        target = _safe_next(request.form.get("next"), url_for("messages_page"))
        return _redirect_with_notice(target, notice="全部消息已标为已读。")

    @app.post("/messages/read")
    def message_read_one():
        try:
            event_id = int(request.form.get("event_id", ""))
        except (TypeError, ValueError):
            abort(404)
        message_key = request.form.get("message_key", "").strip()
        current = {(message["event_id"], message["key"]) for message in _current_messages()}
        if (event_id, message_key) not in current:
            abort(404)

        database = db.get_db()
        database.execute(
            """
            INSERT INTO message_read (event_id, message_key, read_at)
            VALUES (?, ?, ?)
            ON CONFLICT(event_id, message_key) DO NOTHING
            """,
            (event_id, message_key, now_text()),
        )
        database.commit()
        target = _safe_next(request.form.get("next"), url_for("messages_page"))
        return redirect(target)


def register_error_handlers(app):
    @app.errorhandler(404)
    def not_found(_error):
        return render_template("404.html"), 404


# ---------------------------------------------------------------------------
# 导入解析
# ---------------------------------------------------------------------------


def _parse_json_import(text):
    payload = json.loads(text)
    if isinstance(payload, dict) and isinstance(payload.get("events"), list):
        payload = payload["events"]
    if not isinstance(payload, list):
        raise ValueError("JSON 顶层必须是数组，或包含 events 数组。")
    if not payload:
        raise ValueError("文件中没有可导入的数据。")
    if len(payload) > 5000:
        raise ValueError("单次最多导入 5000 条纪念日。")
    return payload


def _parse_csv_import(text):
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        raise ValueError("CSV 缺少表头。")
    records = list(reader)
    if not records:
        raise ValueError("文件中没有可导入的数据。")
    if len(records) > 5000:
        raise ValueError("单次最多导入 5000 条纪念日。")
    return records


def _normalize_import_record(record):
    if not isinstance(record, dict):
        raise ValueError("记录必须是键值对象。")

    normalized = {}
    for key, value in record.items():
        alias = IMPORT_ALIASES.get(str(key).strip())
        if alias:
            normalized[alias] = value

    name = str(normalized.get("name") or "").strip()
    if not name:
        raise ValueError("缺少名称。")
    if len(name) > 80:
        raise ValueError("名称超过 80 个字符。")

    raw_type = str(normalized.get("type") or "").strip()
    event_type = TYPE_ALIASES.get(raw_type)
    if not event_type:
        raise ValueError("类型无效。")

    raw_importance = str(normalized.get("importance") or "").strip()
    importance = IMPORTANCE_ALIASES.get(raw_importance)
    if not importance:
        raise ValueError("重要度无效。")

    repeat_yearly = _import_bool(normalized.get("repeat_yearly", 1), "是否重复")
    budget_min = _import_int(normalized.get("budget_min"), "预算下限")
    budget_max = _import_int(normalized.get("budget_max"), "预算上限")
    if budget_min < 0 or budget_max < 0:
        raise ValueError("预算不能为负数。")
    if budget_min > budget_max:
        raise ValueError("预算上限不能小于下限。")

    full_date = _import_date(normalized.get("full_date"), "完整日期")
    month = _optional_int(normalized.get("month"), "月份")
    day = _optional_int(normalized.get("day"), "日期")

    start_year = _optional_int(normalized.get("start_year"), "开始年份")
    if start_year is not None:
        if start_year < 1900 or start_year > date.today().year:
            raise ValueError("开始年份应在 1900 年到今年之间。")

    if repeat_yearly:
        if month is None or day is None:
            if full_date is None:
                raise ValueError("重复纪念日缺少月份或日期。")
            month, day = full_date.month, full_date.day
        try:
            date(2024, month, day)
        except ValueError:
            raise ValueError("月份或日期无效。")
        full_date_value = None
    else:
        if full_date is None:
            raise ValueError("非重复纪念日必须提供有效的完整日期。")
        month, day = full_date.month, full_date.day
        start_year = None
        full_date_value = full_date.isoformat()

    relation = str(normalized.get("relation") or "").strip()
    interests = ",".join(
        gift_engine.split_tags(normalized.get("interests") or "")
    )
    note = str(normalized.get("note") or "").strip()
    if len(note) > 1000:
        raise ValueError("备注超过 1000 个字符。")
    created_at = str(normalized.get("created_at") or "").strip() or now_text()

    return {
        "name": name,
        "month": month,
        "day": day,
        "full_date": full_date_value,
        "repeat_yearly": 1 if repeat_yearly else 0,
        "type": event_type,
        "importance": importance,
        "relation": relation,
        "interests": interests,
        "budget_min": budget_min,
        "budget_max": budget_max,
        "start_year": start_year,
        "note": note,
        "created_at": created_at,
    }


def _import_bool(value, field_name):
    if isinstance(value, bool):
        return value
    text = str(value).strip().casefold()
    if text in {"1", "true", "yes", "是", "重复"}:
        return True
    if text in {"0", "false", "no", "否", "不重复", ""}:
        return False
    raise ValueError(f"{field_name}必须是是/否或 1/0。")


def _optional_int(value, field_name):
    if value is None or str(value).strip() == "":
        return None
    return _import_int(value, field_name)


def _import_int(value, field_name):
    try:
        return int(value)
    except (TypeError, ValueError):
        raise ValueError(f"{field_name}必须是整数。")


def _import_date(value, field_name):
    if value is None or str(value).strip() == "":
        return None
    try:
        return datetime.strptime(str(value).strip(), "%Y-%m-%d").date()
    except ValueError:
        raise ValueError(f"{field_name}格式应为 YYYY-MM-DD。")


app = create_app()


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=True)
