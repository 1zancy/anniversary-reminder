"""站内消息生成。

消息不存正文，只在每次页面渲染时根据当前日期实时生成；
数据库里的 message_read 只保存已读状态。
message_key 对同一次纪念日周期保持稳定。
"""

from .dates import date_label, next_occurrence
from .reminder import build_timeline

TYPE_LABELS = {
    "today": "今日纪念日",
    "task_today": "今日待办",
    "upcoming": "临近提醒",
    "task_overdue": "逾期任务",
    "overbudget": "预算提醒",
}

TYPE_PRIORITY = {
    "today": 0,
    "task_overdue": 1,
    "task_today": 2,
    "upcoming": 3,
    "overbudget": 4,
}


def _is_repeat(event):
    return bool(int(event["repeat_yearly"]))


def generate_messages(events, today, done_status_map=None, budget_alerts=None, read_keys=None):
    """生成当前日期下的全部站内消息。

    events: 全部纪念日记录
    done_status_map: {event_id: {task_key: done}}
    budget_alerts: [{event_id, total_min, total_max, budget_max, ...}]
    read_keys: {(event_id, message_key)}
    """
    done_status_map = done_status_map or {}
    budget_alerts = budget_alerts or []
    read_keys = read_keys or set()
    alert_map = {int(item["event_id"]): item for item in budget_alerts}

    messages = []
    seen = set()

    def add(event, key, message_type, title, body, occurrence, extra=None):
        identity = (int(event["id"]), key)
        if identity in seen:
            return
        seen.add(identity)
        item = {
            "key": key,
            "event_id": int(event["id"]),
            "event_name": event["name"],
            "type": message_type,
            "type_label": TYPE_LABELS[message_type],
            "title": title,
            "body": body,
            "date": occurrence,
            "date_label": date_label(occurrence),
            "read": identity in read_keys,
            "priority": TYPE_PRIORITY[message_type],
        }
        if extra:
            item.update(extra)
        messages.append(item)

    for event in events:
        occurrence = next_occurrence(event, today)
        remaining = (occurrence - today).days
        done_map = done_status_map.get(int(event["id"]), {})

        # 非重复纪念日已经过去时，不再生成准备类消息。
        if remaining < 0 and not _is_repeat(event):
            continue

        occurrence_key = occurrence.isoformat()

        if remaining == 0:
            add(
                event,
                f"today_{event['id']}_{occurrence_key}",
                "today",
                f"今天是 {event['name']}",
                f"今天是 {event['name']}，别忘了送祝福。",
                occurrence,
                {"days_left": 0},
            )

        timeline = build_timeline(event, remaining, done_map)
        for node in timeline:
            if node["done"]:
                continue
            if node["due_in"] == 0:
                add(
                    event,
                    f"task_{event['id']}_{node['task_key']}_{occurrence_key}",
                    "task_today",
                    f"今日待办：{node['title']}",
                    f"{event['name']} 的「{node['title']}」今天到期，记得完成。",
                    occurrence,
                    {"task_key": node["task_key"], "days_left": remaining},
                )
            elif node["due_in"] < 0:
                add(
                    event,
                    f"overdue_{event['id']}_{node['task_key']}_{occurrence_key}",
                    "task_overdue",
                    f"任务已逾期：{node['title']}",
                    f"{event['name']} 的「{node['title']}」已逾期 {abs(node['due_in'])} 天，请尽快完成。",
                    occurrence,
                    {
                        "task_key": node["task_key"],
                        "due_in": node["due_in"],
                        "days_left": remaining,
                    },
                )

        if 1 <= remaining <= 7:
            add(
                event,
                f"upcoming_{event['id']}_{occurrence_key}",
                "upcoming",
                f"{event['name']} 还有 {remaining} 天",
                f"距离 {event['name']}（{occurrence.month}月{occurrence.day}日）还有 {remaining} 天，提前准备一下吧。",
                occurrence,
                {"days_left": remaining},
            )

        alert = alert_map.get(int(event["id"]))
        if alert and alert["total_max"] > alert["budget_max"]:
            total_min = int(alert["total_min"])
            total_max = int(alert["total_max"])
            budget_max = int(alert["budget_max"])
            level = "已超出" if total_min > budget_max else "可能超出"
            add(
                event,
                f"overbudget_{event['id']}_{occurrence_key}",
                "overbudget",
                "心愿单超预算",
                (
                    f"{event['name']} 的礼物总价区间为 ¥{total_min:,}–¥{total_max:,}，"
                    f"{level}预算上限 ¥{budget_max:,}。"
                ),
                occurrence,
                {
                    "total_min": total_min,
                    "total_max": total_max,
                    "budget_max": budget_max,
                    "days_left": remaining,
                },
            )

    messages.sort(
        key=lambda item: (
            item["priority"],
            item.get("due_in", item.get("days_left", 0)),
            item["event_id"],
        )
    )
    return messages


def unread_count(messages):
    """未读消息数量。"""
    return sum(1 for message in messages if not message["read"])
