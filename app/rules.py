"""绩效计算规则配置。

依据开发文档第 6 章的完整规则实现，所有参数均可在「规则配置」页修改
（文档 7.6 / 14：所有规则必须支持后台修改，不能写死）。
比例类参数以小数表示，如 0.03 = 3%。
"""
import json

from .db import get_db

DEFAULT_RULES = {
    # 6.2.1 / 6.3.1 / 6.4.1 各岗位职级底薪，新建员工时自动带出，可手动调整
    "base_salary": {
        "教管": {"普通": 4500, "高级": 5500, "资深": 6500},
        "GPA管家": {"普通": 4700, "高级": 4700, "资深": 4700},
        "主管": {"主管": 5700},
    },
    # 6.2.2 满勤奖，非满勤为 0
    "full_attendance_bonus": 300,
    # ---- 6.2 教管 ----
    "jiaoguan": {
        "settle_weight": 0.8,      # 绩效量 = 结算订单绩效量 × 80%
        "score_weight": 0.2,       # + 出分订单绩效量 × 20%
        "gpa_vip_weight": 0.4,     # + GPA大客户订单绩效量 × 40%
        "deduct_base": 5000,       # 教管绩效 = (总绩效量 - 5000) × 提成系数
        # 6.2.4 提成系数阶梯：[绩效量下限, 系数]，从高到低取首个满足项
        "commission_tiers": [
            [30000, 0.5], [20000, 0.4], [15000, 0.3],
            [10000, 0.2], [5000, 0.1], [0, 0],
        ],
    },
    # ---- 6.3 GPA管家 ----
    "gpa": {
        "project_plan_price": 50,      # 项目计划书 元/个
        "project_follow_price": 90,    # 项目跟进度 元/个
        "project_finish_price": 20,    # 项目收尾 元/个
        "consume_threshold": 0.8,      # 消耗完成达到该比例才发项目绩效
        "upgrade_price": 40,           # 升级订单 元/单
        "scatter_base": 10,            # 零散订单每月基础量（超出部分计价）
        "scatter_price": 0,            # 零散订单超额单价，默认0由管理员维护
        "thesis_price": 50,            # 大论文订单 元/单
        "pass_price": 10,              # 基础订单Pass 元/单
        "high_score_price": 20,        # 高分订单 元/单
    },
    # ---- 6.4 主管 ----
    "supervisor": {
        # 6.4.2 个人派单绩效
        "dispatch_target": 20, "dispatch_bonus": 200,
        # 6.4.3 写手招聘使用绩效
        "new_writer_target": 0.40, "new_writer_bonus": 300,
        # 6.4.4 日均派单率绩效：满额 × 发放比例，[派单率下限, 比例]从高到低取首个满足项
        "daily_dispatch_full": 500,
        "daily_dispatch_tiers": [[0.9, 1.0], [0.8, 1.0], [0.7, 0.8], [0, 0.6]],
        # 6.4.5 退单绩效：满额800；超过3%扣500；超过2%发0；其余按阶梯比例
        "refund_full": 800,
        "refund_penalty_over": 0.03, "refund_penalty": 500,
        "refund_zero_over": 0.02,
        "refund_tiers": [[0.015, 0.6], [0.01, 1.0], [0, 1.5]],
        # 6.4.6 挂科绩效：≤2% 发固定1000；其余按满额200 × 比例，[挂科率上限, 比例]取首个满足项
        "fail_top_max": 0.02, "fail_top_amount": 1000,
        "fail_full": 200,
        "fail_tiers": [[0.03, 1.0], [0.04, 0.6]],   # 超出最后一档发0
        # 6.4.7 高分奖励：退单率低于3%才发放，[高分率下限, 元/高分单]从高到低取首个满足项
        "high_score_refund_gate": 0.03,
        "high_score_tiers": [
            [0.10, 50], [0.09, 40], [0.08, 35], [0.07, 30],
            [0.06, 25], [0.05, 20], [0.04, 15], [0.03, 10],
        ],
        # 6.4.5 产品部责任售后扣款 元/条
        "after_sale_fee": 20,
    },
    # ---- 考勤：人事未直接导入「考勤扣款」金额时按以下规则自动计算 ----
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
