"""SQLite 数据库初始化、连接管理与示例数据。

本项目是单用户本地应用，不需要登录体系；
数据库文件默认位于项目根目录下的 anniversary.db。
"""

import os
import sqlite3
from datetime import date, datetime, timedelta

from flask import current_app, g

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_DB_PATH = os.path.join(BASE_DIR, "anniversary.db")


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    month INTEGER NOT NULL CHECK (month BETWEEN 1 AND 12),
    day INTEGER NOT NULL CHECK (day BETWEEN 1 AND 31),
    full_date TEXT,
    repeat_yearly INTEGER NOT NULL DEFAULT 1 CHECK (repeat_yearly IN (0, 1)),
    type TEXT NOT NULL CHECK (type IN ('birthday', 'festival', 'custom')),
    importance TEXT NOT NULL CHECK (importance IN ('high', 'mid', 'low')),
    relation TEXT NOT NULL DEFAULT '',
    interests TEXT NOT NULL DEFAULT '',
    budget_min INTEGER NOT NULL DEFAULT 0 CHECK (budget_min >= 0),
    budget_max INTEGER NOT NULL DEFAULT 0 CHECK (budget_max >= budget_min),
    start_year INTEGER,
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS gifts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    category TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    price_min INTEGER NOT NULL CHECK (price_min >= 0),
    price_max INTEGER NOT NULL CHECK (price_max >= price_min),
    relations TEXT NOT NULL DEFAULT '',
    interests TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS event_gifts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id INTEGER NOT NULL,
    gift_id INTEGER NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('wishlist', 'purchased', 'gifted')),
    updated_at TEXT NOT NULL,
    UNIQUE (event_id, gift_id),
    FOREIGN KEY (event_id) REFERENCES events(id) ON DELETE CASCADE,
    FOREIGN KEY (gift_id) REFERENCES gifts(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS task_status (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id INTEGER NOT NULL,
    task_key TEXT NOT NULL,
    done INTEGER NOT NULL DEFAULT 0 CHECK (done IN (0, 1)),
    done_at TEXT,
    UNIQUE (event_id, task_key),
    FOREIGN KEY (event_id) REFERENCES events(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS message_read (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id INTEGER NOT NULL,
    message_key TEXT NOT NULL,
    read_at TEXT NOT NULL,
    UNIQUE (event_id, message_key),
    FOREIGN KEY (event_id) REFERENCES events(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_events_name ON events(name);
CREATE INDEX IF NOT EXISTS idx_events_type ON events(type);
CREATE INDEX IF NOT EXISTS idx_event_gifts_event ON event_gifts(event_id);
CREATE INDEX IF NOT EXISTS idx_task_status_event ON task_status(event_id);
CREATE INDEX IF NOT EXISTS idx_message_read_event ON message_read(event_id);
"""


# 36 条示例礼物：覆盖 父母 / 恋人 / 朋友 三种关系、
# 阅读 / 运动 / 音乐 / 美食 / 数码 / 生活 六类兴趣和低中高预算。
SEED_GIFTS = [
    # 阅读
    {
        "name": "大字版经典文学套装",
        "category": "阅读",
        "description": "精选经典文学作品，大字排版更护眼，适合在午后慢慢翻阅。",
        "price_min": 80,
        "price_max": 160,
        "relations": "父母",
        "interests": "阅读",
    },
    {
        "name": "智能墨水屏阅读器",
        "category": "阅读",
        "description": "类纸护眼屏，可放入上千本书，让阅读变成随身的小小书房。",
        "price_min": 600,
        "price_max": 1200,
        "relations": "父母",
        "interests": "阅读,数码",
    },
    {
        "name": "定制书签与阅读灯礼盒",
        "category": "阅读",
        "description": "刻字书签搭配暖光阅读灯，把每一个共读的夜晚都收藏起来。",
        "price_min": 90,
        "price_max": 180,
        "relations": "恋人",
        "interests": "阅读",
    },
    {
        "name": "双人书房桌面套装",
        "category": "阅读",
        "description": "含木质书架、便签与双人杯垫，给两个人的阅读角落添一点仪式感。",
        "price_min": 180,
        "price_max": 360,
        "relations": "恋人",
        "interests": "阅读,生活",
    },
    {
        "name": "年度畅销书盲盒",
        "category": "阅读",
        "description": "从年度好书中随机挑选两三本，适合送给爱读书的老朋友。",
        "price_min": 100,
        "price_max": 200,
        "relations": "朋友",
        "interests": "阅读",
    },
    {
        "name": "便携阅读支架套装",
        "category": "阅读",
        "description": "可折叠阅读支架与书页夹，让通勤和旅行中的阅读更轻松。",
        "price_min": 120,
        "price_max": 260,
        "relations": "朋友",
        "interests": "阅读",
    },
    # 运动
    {
        "name": "轻量健步鞋",
        "category": "运动",
        "description": "轻软缓震的日常健步鞋，陪父母把每天的散步走成小小旅行。",
        "price_min": 200,
        "price_max": 400,
        "relations": "父母",
        "interests": "运动",
    },
    {
        "name": "太极柔力球套装",
        "category": "运动",
        "description": "柔和舒展的轻运动器材，适合父母晨练与公园里的慢时光。",
        "price_min": 60,
        "price_max": 130,
        "relations": "父母",
        "interests": "运动",
    },
    {
        "name": "情侣运动手环",
        "category": "运动",
        "description": "记录步数、心率与睡眠，两个人可以一起完成每日运动目标。",
        "price_min": 300,
        "price_max": 600,
        "relations": "恋人",
        "interests": "运动,数码",
    },
    {
        "name": "双人瑜伽垫",
        "category": "运动",
        "description": "加厚防滑的双人瑜伽垫，在家也能拥有一段舒展的相处时光。",
        "price_min": 100,
        "price_max": 200,
        "relations": "恋人",
        "interests": "运动,生活",
    },
    {
        "name": "羽毛球双拍礼盒",
        "category": "运动",
        "description": "轻量球拍搭配耐打羽毛球，周末约上朋友去球场出出汗。",
        "price_min": 200,
        "price_max": 450,
        "relations": "朋友",
        "interests": "运动",
    },
    {
        "name": "专业筋膜枪",
        "category": "运动",
        "description": "多档位放松肌肉，适合经常运动或久坐的朋友。",
        "price_min": 400,
        "price_max": 900,
        "relations": "朋友",
        "interests": "运动,生活",
    },
    # 音乐
    {
        "name": "复古便携收音机",
        "category": "音乐",
        "description": "旋钮调频、木质纹理，给喜欢老歌的父母一台温柔的随身收音机。",
        "price_min": 150,
        "price_max": 300,
        "relations": "父母",
        "interests": "音乐",
    },
    {
        "name": "戏曲随身听套装",
        "category": "音乐",
        "description": "预存经典戏曲选段，配大按键耳机，让父母出门也能听个尽兴。",
        "price_min": 90,
        "price_max": 180,
        "relations": "父母",
        "interests": "音乐",
    },
    {
        "name": "定制黑胶唱片",
        "category": "音乐",
        "description": "把两个人的歌单做成一张可收藏的黑胶唱片，唱针落下就是回忆。",
        "price_min": 400,
        "price_max": 900,
        "relations": "恋人",
        "interests": "音乐",
    },
    {
        "name": "情侣降噪蓝牙耳机",
        "category": "数码",
        "description": "一人一副的通勤耳机，降噪之后世界安静，只留下喜欢的歌。",
        "price_min": 500,
        "price_max": 1200,
        "relations": "恋人",
        "interests": "音乐,数码",
    },
    {
        "name": "迷你蓝牙音箱",
        "category": "音乐",
        "description": "掌心大小的音箱，露营、聚会和独处时都能放一首喜欢的歌。",
        "price_min": 100,
        "price_max": 250,
        "relations": "朋友",
        "interests": "音乐,数码",
    },
    {
        "name": "音乐节双人门票",
        "category": "音乐",
        "description": "一起奔赴一场现场音乐节，把喜欢的歌留在同一个夏夜。",
        "price_min": 600,
        "price_max": 1500,
        "relations": "朋友",
        "interests": "音乐,生活",
    },
    # 美食
    {
        "name": "坚果养生礼盒",
        "category": "美食",
        "description": "每日一小袋的混合坚果，方便父母补充能量，也照顾健康。",
        "price_min": 100,
        "price_max": 200,
        "relations": "父母",
        "interests": "美食",
    },
    {
        "name": "多功能破壁机",
        "category": "美食",
        "description": "豆浆、米糊、浓汤一机完成，让父母的早餐多一种温暖选择。",
        "price_min": 500,
        "price_max": 1000,
        "relations": "父母",
        "interests": "美食,生活",
    },
    {
        "name": "手工巧克力花束",
        "category": "美食",
        "description": "花束造型的手工巧克力，甜度刚好，适合纪念日的小惊喜。",
        "price_min": 100,
        "price_max": 200,
        "relations": "恋人",
        "interests": "美食",
    },
    {
        "name": "双人烛光晚餐券",
        "category": "美食",
        "description": "一次不用洗碗的浪漫晚餐，把庆祝留给餐桌和彼此。",
        "price_min": 500,
        "price_max": 1000,
        "relations": "恋人",
        "interests": "美食,生活",
    },
    {
        "name": "网红零食大礼包",
        "category": "美食",
        "description": "一大箱各地风味零食，适合朋友聚会时边聊边拆。",
        "price_min": 60,
        "price_max": 150,
        "relations": "朋友",
        "interests": "美食",
    },
    {
        "name": "精品咖啡豆礼盒",
        "category": "美食",
        "description": "三种风味的手冲咖啡豆，送给喜欢在周末慢慢冲一杯的朋友。",
        "price_min": 150,
        "price_max": 300,
        "relations": "朋友",
        "interests": "美食,生活",
    },
    # 数码
    {
        "name": "大字体智能音箱",
        "category": "数码",
        "description": "大按键大字屏，能听歌、听戏、查天气，让父母用得更顺手。",
        "price_min": 200,
        "price_max": 400,
        "relations": "父母",
        "interests": "数码,音乐",
    },
    {
        "name": "智能血压手表",
        "category": "数码",
        "description": "随时记录心率与血压趋势，给父母的健康多一份日常守护。",
        "price_min": 600,
        "price_max": 1200,
        "relations": "父母",
        "interests": "数码,运动",
    },
    {
        "name": "拍立得相机礼盒",
        "category": "数码",
        "description": "按下快门就能拿到一张实体照片，把纪念日的笑容留在手边。",
        "price_min": 500,
        "price_max": 1000,
        "relations": "恋人",
        "interests": "数码,生活",
    },
    {
        "name": "情侣手机壳与充电宝套装",
        "category": "数码",
        "description": "成对手机壳配轻薄充电宝，是每天都用得上的小默契。",
        "price_min": 100,
        "price_max": 200,
        "relations": "恋人",
        "interests": "数码",
    },
    {
        "name": "机械键盘",
        "category": "数码",
        "description": "清脆手感与柔和背光，送给喜欢敲代码、写东西或打游戏的朋友。",
        "price_min": 300,
        "price_max": 700,
        "relations": "朋友",
        "interests": "数码",
    },
    {
        "name": "无线蓝牙耳机",
        "category": "数码",
        "description": "轻巧入耳、续航稳定，适合通勤、运动和日常听歌。",
        "price_min": 200,
        "price_max": 500,
        "relations": "朋友",
        "interests": "数码,音乐",
    },
    # 生活
    {
        "name": "恒温按摩泡脚桶",
        "category": "生活",
        "description": "恒温加热与足底按摩，让父母在忙碌一天后好好放松。",
        "price_min": 400,
        "price_max": 800,
        "relations": "父母",
        "interests": "生活",
    },
    {
        "name": "记忆棉护颈枕",
        "category": "生活",
        "description": "贴合颈椎曲线的记忆棉枕，送给总说睡不好的父母。",
        "price_min": 100,
        "price_max": 200,
        "relations": "父母",
        "interests": "生活",
    },
    {
        "name": "香薰蜡烛礼盒",
        "category": "生活",
        "description": "三种温柔香调，点燃后让房间慢慢变成放松的小宇宙。",
        "price_min": 100,
        "price_max": 250,
        "relations": "恋人",
        "interests": "生活",
    },
    {
        "name": "定制情侣睡衣",
        "category": "生活",
        "description": "柔软亲肤的家居服，可以绣上名字或纪念日，日常又专属。",
        "price_min": 200,
        "price_max": 400,
        "relations": "恋人",
        "interests": "生活",
    },
    {
        "name": "桌面绿植礼盒",
        "category": "生活",
        "description": "好养的迷你绿植搭配陶盆，给朋友的桌面添一点生机。",
        "price_min": 50,
        "price_max": 120,
        "relations": "朋友",
        "interests": "生活",
    },
    {
        "name": "便携保温杯",
        "category": "生活",
        "description": "轻量随行保温杯，冬天暖手、夏天保冷，是很实用的陪伴。",
        "price_min": 100,
        "price_max": 200,
        "relations": "朋友",
        "interests": "生活",
    },
]


def get_db():
    """取得当前请求的数据库连接。"""
    if "db" not in g:
        g.db = sqlite3.connect(current_app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


def close_db(_error=None):
    """请求结束时关闭数据库连接。"""
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    """建表，并在表为空时写入示例数据。"""
    db = get_db()
    db.executescript(SCHEMA_SQL)
    db.commit()
    _seed_events(db)
    _seed_gifts(db)


def init_app(app):
    """注册 Flask 的数据库生命周期，并确保数据库已初始化。"""
    app.teardown_appcontext(close_db)
    os.makedirs(os.path.dirname(app.config["DATABASE"]), exist_ok=True)
    with app.app_context():
        init_db()


def _seed_events(db):
    count = db.execute("SELECT COUNT(*) AS n FROM events").fetchone()["n"]
    if count:
        return

    today = date.today()
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    first_birthday = today + timedelta(days=21)
    custom_day = today + timedelta(days=48)

    rows = [
        (
            "妈妈的生日",
            first_birthday.month,
            first_birthday.day,
            None,
            1,
            "birthday",
            "high",
            "父母",
            "阅读,美食",
            300,
            800,
            max(1900, today.year - 30),
            "提前订一束花，陪妈妈吃顿喜欢的饭。",
            now,
        ),
        (
            "圣诞节",
            12,
            25,
            None,
            1,
            "festival",
            "mid",
            "恋人",
            "美食,音乐",
            200,
            500,
            max(1900, today.year - 5),
            "一起布置圣诞树，交换一份小礼物。",
            now,
        ),
        (
            "相识纪念日",
            custom_day.month,
            custom_day.day,
            None,
            1,
            "custom",
            "low",
            "朋友",
            "运动,数码",
            100,
            300,
            max(1900, today.year - 4),
            "从一场球赛开始认识，每年都要一起运动一次。",
            now,
        ),
    ]
    db.executemany(
        """
        INSERT INTO events
        (name, month, day, full_date, repeat_yearly, type, importance,
         relation, interests, budget_min, budget_max, start_year, note, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        rows,
    )
    db.commit()


def _seed_gifts(db):
    count = db.execute("SELECT COUNT(*) AS n FROM gifts").fetchone()["n"]
    if count:
        return

    db.executemany(
        """
        INSERT INTO gifts
        (name, category, description, price_min, price_max, relations, interests)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (
                gift["name"],
                gift["category"],
                gift["description"],
                gift["price_min"],
                gift["price_max"],
                gift["relations"],
                gift["interests"],
            )
            for gift in SEED_GIFTS
        ],
    )
    db.commit()
