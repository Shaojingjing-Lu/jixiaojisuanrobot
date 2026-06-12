"""SQLite 数据库连接与建表。"""
import os
import sqlite3

from flask import current_app, g
from werkzeug.security import generate_password_hash

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL,                 -- admin/supervisor/hr/finance
    department TEXT DEFAULT '',
    status TEXT NOT NULL DEFAULT '启用', -- 启用/停用
    created_at TEXT DEFAULT (datetime('now', 'localtime'))
);

CREATE TABLE IF NOT EXISTS employees (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    emp_no TEXT DEFAULT '',
    department TEXT NOT NULL,
    position TEXT NOT NULL,             -- 教管/GPA管家/主管
    grade TEXT NOT NULL DEFAULT '普通',  -- 普通/高级/资深/主管
    base_salary REAL NOT NULL DEFAULT 0,
    full_attendance_bonus REAL NOT NULL DEFAULT 300,
    hire_date TEXT DEFAULT '',
    active INTEGER NOT NULL DEFAULT 1,  -- 1在职 0离职
    note TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS perf_jiaoguan (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    month TEXT NOT NULL,
    employee_name TEXT NOT NULL,
    grade TEXT DEFAULT '',
    settle_amount REAL NOT NULL DEFAULT 0,   -- 当月结算订单绩效量
    score_amount REAL NOT NULL DEFAULT 0,    -- 当月出分订单绩效量
    gpa_vip_amount REAL DEFAULT 0,           -- GPA大客户订单绩效量
    s_teachers REAL DEFAULT 0,
    a_teachers REAL DEFAULT 0,
    bc_teachers REAL DEFAULT 0,
    dispatch_count REAL DEFAULT 0,           -- 当月派单量
    dept_avg_dispatch REAL DEFAULT 0,        -- 部门平均派单量
    note TEXT DEFAULT '',
    UNIQUE(month, employee_name)
);

CREATE TABLE IF NOT EXISTS perf_gpa (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    month TEXT NOT NULL,
    employee_name TEXT NOT NULL,
    base_done REAL NOT NULL DEFAULT 0,       -- 学年包/毕业无忧基础完成量
    consume_ratio REAL NOT NULL DEFAULT 0,   -- 消耗完成比例 0~1
    upgrade_orders REAL NOT NULL DEFAULT 0,
    scatter_orders REAL NOT NULL DEFAULT 0,
    thesis_orders REAL NOT NULL DEFAULT 0,
    pass_count REAL NOT NULL DEFAULT 0,
    high_score_count REAL NOT NULL DEFAULT 0,
    refund_rate REAL DEFAULT 0,              -- 0~1
    note TEXT DEFAULT '',
    UNIQUE(month, employee_name)
);

CREATE TABLE IF NOT EXISTS perf_supervisor (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    month TEXT NOT NULL,
    employee_name TEXT NOT NULL,
    personal_dispatch REAL NOT NULL DEFAULT 0,
    new_writer_rate REAL NOT NULL DEFAULT 0,   -- 0~1
    daily_dispatch_rate REAL NOT NULL DEFAULT 0,
    refund_rate REAL NOT NULL DEFAULT 0,
    fail_rate REAL NOT NULL DEFAULT 0,         -- 挂科率
    high_score_rate REAL NOT NULL DEFAULT 0,
    high_score_count REAL NOT NULL DEFAULT 0,
    after_sale_count REAL DEFAULT 0,           -- 产品部责任售后条数
    note TEXT DEFAULT '',
    UNIQUE(month, employee_name)
);

CREATE TABLE IF NOT EXISTS attendance (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    month TEXT NOT NULL,
    employee_name TEXT NOT NULL,
    due_days REAL NOT NULL DEFAULT 0,
    actual_days REAL NOT NULL DEFAULT 0,
    late_count REAL DEFAULT 0,
    early_count REAL DEFAULT 0,
    leave_days REAL DEFAULT 0,
    absent_days REAL DEFAULT 0,
    is_full INTEGER NOT NULL DEFAULT 0,       -- 是否满勤
    deduction REAL,                           -- 人事直接导入的考勤扣款，可为空
    note TEXT DEFAULT '',
    UNIQUE(month, employee_name)
);

CREATE TABLE IF NOT EXISTS salary_results (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    month TEXT NOT NULL,
    employee_id INTEGER NOT NULL,
    employee_name TEXT NOT NULL,
    department TEXT NOT NULL,
    position TEXT NOT NULL,
    grade TEXT NOT NULL,
    base_salary REAL NOT NULL DEFAULT 0,
    full_bonus REAL NOT NULL DEFAULT 0,
    post_perf REAL NOT NULL DEFAULT 0,        -- 岗位绩效
    mgmt_perf REAL NOT NULL DEFAULT 0,        -- 管理绩效
    reward REAL NOT NULL DEFAULT 0,           -- 奖励
    deduction REAL NOT NULL DEFAULT 0,        -- 扣款
    gross REAL NOT NULL DEFAULT 0,            -- 应发工资
    adjustment REAL NOT NULL DEFAULT 0,       -- 复核时手动调整金额
    adjustment_reason TEXT DEFAULT '',        -- 调整原因
    detail_json TEXT NOT NULL DEFAULT '[]',   -- 明细分项
    flags TEXT DEFAULT '',                    -- 异常提示
    status TEXT NOT NULL DEFAULT '待复核',     -- 待复核/已复核/已核算/已发放
    calculated_at TEXT DEFAULT (datetime('now', 'localtime')),
    UNIQUE(month, employee_id)
);

CREATE TABLE IF NOT EXISTS rule_config (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(current_app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


def close_db(e=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


# 旧库升级：新增列的兼容迁移（列已存在时忽略报错）
MIGRATIONS = [
    "ALTER TABLE perf_supervisor ADD COLUMN after_sale_count REAL DEFAULT 0",
    "ALTER TABLE salary_results ADD COLUMN adjustment REAL NOT NULL DEFAULT 0",
    "ALTER TABLE salary_results ADD COLUMN adjustment_reason TEXT DEFAULT ''",
]


def init_db(app):
    os.makedirs(os.path.dirname(app.config["DATABASE"]), exist_ok=True)
    with sqlite3.connect(app.config["DATABASE"]) as db:
        db.executescript(SCHEMA)
        for sql in MIGRATIONS:
            try:
                db.execute(sql)
            except sqlite3.OperationalError:
                pass
        cur = db.execute("SELECT COUNT(*) FROM users")
        if cur.fetchone()[0] == 0:
            db.execute(
                "INSERT INTO users (username, password_hash, role, department) VALUES (?,?,?,?)",
                ("admin", generate_password_hash("admin123"), "admin", ""),
            )
        db.commit()


def init_app(app):
    app.teardown_appcontext(close_db)
    init_db(app)
