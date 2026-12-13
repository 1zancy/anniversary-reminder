"""公历日期相关计算。

所有日期均按服务器本地日期处理，不做时区转换。
重复纪念日在平年遇到 2 月 29 日时，按 2 月 28 日处理。
"""

import calendar
from datetime import date, datetime

# 规则公历节日：按“某月第 n 个星期几”计算。
# 通过节日名称识别，仅限于每年重复的节日类型。
RULE_HOLIDAYS = {
    "母亲节": {"month": 5, "weekday": calendar.SUNDAY, "nth": 2, "label": "5 月第二个周日"},
    "父亲节": {"month": 6, "weekday": calendar.SUNDAY, "nth": 3, "label": "6 月第三个周日"},
}

FIXED_HOLIDAYS = [
    {"key": "new_year", "name": "元旦", "month": 1, "day": 1},
    {"key": "valentine", "name": "情人节", "month": 2, "day": 14},
    {"key": "labour", "name": "劳动节", "month": 5, "day": 1},
    {"key": "national", "name": "国庆节", "month": 10, "day": 1},
    {"key": "christmas", "name": "圣诞节", "month": 12, "day": 25},
]

WEEKDAY_NAMES = ["星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日"]


def _value(event, key, default=None):
    """同时兼容 sqlite3.Row 与普通 dict 的读取方式。"""
    try:
        value = event[key]
    except (KeyError, IndexError, TypeError):
        return default
    return default if value is None else value


def safe_date(year, month, day):
    """构造日期；重复纪念日的 2/29 在平年回退到 2/28。"""
    try:
        return date(year, month, day)
    except ValueError:
        if month == 2 and day == 29:
            return date(year, 2, 28)
        raise


def parse_full_date(event):
    """读取 full_date 字段，返回 date 或 None。"""
    raw = _value(event, "full_date")
    if not raw:
        return None
    try:
        return datetime.strptime(str(raw), "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return None


def nth_weekday(year, month, weekday, nth):
    """计算某年某月第 n 个星期几对应的日期。"""
    first_day = date(year, month, 1)
    offset = (weekday - first_day.weekday()) % 7
    day = 1 + offset + (nth - 1) * 7
    return date(year, month, day)


def is_rule_holiday(event):
    """判断是否为内置的规则公历节日。"""
    return (
        bool(int(_value(event, "repeat_yearly", 0)))
        and _value(event, "type") == "festival"
        and _value(event, "name") in RULE_HOLIDAYS
    )


def occurrence_in_year(event, year):
    """计算纪念日在指定年份的日期。

    重复纪念日忽略最初填入的年份，只取月、日；
    母亲节、父亲节等规则节日则按当年的第几个周日计算。
    """
    rule = RULE_HOLIDAYS.get(_value(event, "name"))
    if (
        rule
        and bool(int(_value(event, "repeat_yearly", 0)))
        and _value(event, "type") == "festival"
    ):
        return nth_weekday(year, rule["month"], rule["weekday"], rule["nth"])

    month = int(_value(event, "month"))
    day = int(_value(event, "day"))
    return safe_date(year, month, day)


def next_occurrence(event, today=None):
    """返回纪念日的下一次日期。

    重复纪念日先取今年，若已早于今天则取明年；
    非重复纪念日使用 full_date。
    """
    today = today or date.today()

    if not bool(int(_value(event, "repeat_yearly", 0))):
        full = parse_full_date(event)
        if full:
            return full
        # 数据中缺少完整日期时，退化到按月日计算，避免页面崩溃。
        return safe_date(today.year, int(_value(event, "month")), int(_value(event, "day")))

    current = occurrence_in_year(event, today.year)
    if current < today:
        current = occurrence_in_year(event, today.year + 1)
    return current


def days_left(event, today=None):
    """距离下一次纪念日的天数，0 表示就是今天。"""
    today = today or date.today()
    return (next_occurrence(event, today) - today).days


def countdown_text(days):
    """倒计时的简短文案。"""
    if days == 0:
        return "就是今天"
    if days > 0:
        return f"还有 {days} 天"
    return f"已经过去 {abs(days)} 天"


def due_text(due_in):
    """准备任务的到期文案。"""
    if due_in == 0:
        return "今天到期"
    if due_in > 0:
        return f"还有 {due_in} 天"
    return f"已逾期 {abs(due_in)} 天"


def occurrence_count(event, occurrence):
    """重复纪念日累计到第几次；没有 start_year 时返回 None。"""
    if not bool(int(_value(event, "repeat_yearly", 0))):
        return None
    start_year = _value(event, "start_year")
    if not start_year:
        return None
    try:
        count = occurrence.year - int(start_year) + 1
    except (TypeError, ValueError):
        return None
    return count if count > 0 else None


def meaning_text(event, occurrence, today=None):
    """列表、详情中展示的累计意义。"""
    today = today or date.today()
    count = occurrence_count(event, occurrence)
    if count is not None:
        return f"这是第 {count} 次"

    if not bool(int(_value(event, "repeat_yearly", 0))):
        delta = (occurrence - today).days
        if delta > 0:
            return f"还有 {delta} 天"
        if delta == 0:
            return "就是今天"
        return f"已经 {abs(delta)} 天"
    return ""


def date_label(value, include_year=True):
    """将日期格式化为中文可读文案。"""
    if not value:
        return ""
    if include_year:
        return f"{value.year}年{value.month}月{value.day}日"
    return f"{value.month}月{value.day}日"


def weekday_text(value):
    """返回日期对应的中文星期。"""
    return WEEKDAY_NAMES[value.weekday()] if value else ""


def holiday_templates(year):
    """返回内置公历节日模板。

    母亲节、父亲节的日期按传入年份实时计算；
    固定日期节日保持月日不变。
    """
    result = []
    for item in FIXED_HOLIDAYS:
        holiday_date = safe_date(year, item["month"], item["day"])
        result.append(
            {
                "key": item["key"],
                "name": item["name"],
                "month": item["month"],
                "day": item["day"],
                "date_label": f"{item['month']}月{item['day']}日",
                "rule_label": "公历固定日期",
                "is_rule": False,
                "date": holiday_date,
            }
        )

    for name in ("母亲节", "父亲节"):
        rule = RULE_HOLIDAYS[name]
        holiday_date = nth_weekday(year, rule["month"], rule["weekday"], rule["nth"])
        result.append(
            {
                "key": "mothers_day" if name == "母亲节" else "fathers_day",
                "name": name,
                "month": holiday_date.month,
                "day": holiday_date.day,
                "date_label": f"{holiday_date.month}月{holiday_date.day}日",
                "rule_label": rule["label"],
                "is_rule": True,
                "date": holiday_date,
            }
        )
    return result
