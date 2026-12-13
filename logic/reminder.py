"""准备时间线：按纪念日类型、重要度生成节点，并与完成状态合并。"""

from .dates import due_text

# 不同重要度的准备期。
PREP_DAYS = {
    "high": 30,
    "mid": 14,
    "low": 3,
}

# 节点模板是稳定的，task_key 由“类型_offset”组成。
TASK_TEMPLATES = {
    "birthday": [
        (30, "开始构思礼物"),
        (14, "确定礼物并下单"),
        (7, "预订蛋糕或餐厅"),
        (1, "准备好祝福语"),
    ],
    "festival": [
        (14, "确认节日安排"),
        (7, "准备节日礼物"),
        (1, "发送祝福"),
    ],
    "custom": [
        (14, "准备纪念日安排"),
        (1, "确认细节"),
    ],
}

TYPE_LABELS = {
    "birthday": "生日",
    "festival": "节日",
    "custom": "自定义",
}


def build_timeline(event, days_left, done_map=None):
    """返回当前纪念日应展示的时间线节点。

    done_map 形如 {"birthday_7": True}；
    只保留 offset <= 准备期的节点，因此低重要度生日只会出现 T-1。
    """
    done_map = done_map or {}
    event_type = event["type"]
    importance = event["importance"]
    prep_days = PREP_DAYS.get(importance, 14)
    template = TASK_TEMPLATES.get(event_type, TASK_TEMPLATES["custom"])

    timeline = []
    for offset, title in template:
        if offset > prep_days:
            continue
        task_key = f"{event_type}_{offset}"
        due_in = days_left - offset
        done = bool(done_map.get(task_key, False))
        timeline.append(
            {
                "task_key": task_key,
                "offset": offset,
                "title": title,
                "due_in": due_in,
                "due_text": due_text(due_in),
                "done": done,
            }
        )
    return timeline


def progress_stats(timeline):
    """返回已完成数量、总数和百分比。"""
    total = len(timeline)
    done = sum(1 for node in timeline if node["done"])
    percent = round(done / total * 100) if total else 0
    return done, total, percent


def valid_task_keys(event, days_left):
    """当前可见任务的合法 key 集合，用于防止伪造 toggle 请求。"""
    return {node["task_key"] for node in build_timeline(event, days_left)}
