"""绩效计算规则配置。

开发文档第6章仅给出了通用公式：
    应发工资 = 岗位底薪 + 满勤奖 + 岗位绩效 + 管理绩效 + 奖励 - 扣款
各岗位的具体提成率/单价/阈值未在文档中给出，因此全部做成可配置项，
管理员可在「规则配置」页面调整，以下为默认值。
"""
import json

from .db import get_db

DEFAULT_RULES = {
    # 各岗位职级默认底薪，新建员工时按岗位+职级自动带出，可手动调整
    "base_salary": {
        "教管": {"普通": 4000, "高级": 5000, "资深": 6000},
        "GPA管家": {"普通": 4500, "高级": 5500, "资深": 6500},
        "主管": {"主管": 8000},
    },
    # 默认满勤奖
    "full_attendance_bonus": 300,
    # ---- 教管：岗位绩效 = 各类订单绩效量 × 提成率 ----
    "jiaoguan": {
        "settle_rate": 0.02,     # 当月结算订单绩效量提成率
        "score_rate": 0.02,      # 当月出分订单绩效量提成率
        "gpa_vip_rate": 0.01,    # GPA大客户订单绩效量提成率
    },
    # ---- GPA管家：项目制基础量 × 单价 × 消耗系数 + 各类订单单价 ----
    "gpa": {
        "base_unit_price": 50,        # 学年包/毕业无忧基础完成量单价(元/单)
        # 消耗完成比例阶梯系数：[最低比例, 系数]，从高到低取首个满足项
        "consume_tiers": [[1.0, 1.2], [0.8, 1.0], [0.6, 0.8], [0.0, 0.6]],
        "upgrade_price": 80,          # 升级订单(元/单)
        "scatter_price": 30,          # 零散订单(元/单)
        "thesis_price": 100,          # 大论文订单(元/单)
        "pass_bonus": 20,             # 基础订单Pass奖励(元/单)
        "high_score_bonus": 50,       # 高分订单奖励(元/单)
        # 退单率阶梯扣款：[最低退单率, 扣款金额]，从高到低取首个满足项
        "refund_tiers": [[0.10, 500], [0.05, 200]],
    },
    # ---- 主管：个人派单为岗位绩效，各达标项为管理绩效，高分为奖励 ----
    "supervisor": {
        "dispatch_price": 5,            # 个人派单(元/单)
        "new_writer_target": 0.20,      # 新写手使用率达标线
        "new_writer_bonus": 500,        # 达标奖金
        "daily_dispatch_target": 0.90,  # 日均派单率达标线
        "daily_dispatch_bonus": 500,
        "refund_max": 0.05,             # 退单率不高于该值则达标
        "refund_bonus": 500,
        "fail_max": 0.03,               # 挂科率不高于该值则达标
        "fail_bonus": 500,
        "fail_penalty": 300,            # 挂科率超标扣款
        "high_score_unit": 50,          # 高分单奖励(元/单)
    },
    # ---- 考勤：满勤发满勤奖；未导入“考勤扣款”时按以下规则自动计算 ----
    "attendance": {
        "late_fee": 20,        # 迟到每次扣款
        "early_fee": 20,       # 早退每次扣款
        "leave_factor": 1.0,   # 请假按日薪 × 系数扣款
        "absent_factor": 2.0,  # 旷工按日薪 × 系数扣款
    },
}


def get_rules():
    db = get_db()
    row = db.execute("SELECT value FROM rule_config WHERE key = 'rules'").fetchone()
    if row is None:
        return json.loads(json.dumps(DEFAULT_RULES))
    rules = json.loads(json.dumps(DEFAULT_RULES))
    rules.update(json.loads(row["value"]))
    return rules


def save_rules(rules):
    db = get_db()
    db.execute(
        "INSERT INTO rule_config (key, value) VALUES ('rules', ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (json.dumps(rules, ensure_ascii=False),),
    )
    db.commit()
