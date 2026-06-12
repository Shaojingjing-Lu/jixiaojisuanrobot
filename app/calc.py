"""工资计算引擎。

通用公式（开发文档 6.1）：
    应发工资 = 岗位底薪 + 满勤奖 + 岗位绩效 + 管理绩效 + 奖励 - 扣款

每个计算函数返回 (岗位绩效, 管理绩效, 奖励, 扣款, 明细行列表)，
明细行为 {"项目": ..., "金额": ..., "说明": ...}，用于工资明细页展示。
"""


def _tier(value, tiers):
    """阶梯匹配：tiers 为 [[最低值, 结果], ...]，按最低值从高到低取首个满足项。"""
    for threshold, result in sorted(tiers, key=lambda t: -t[0]):
        if value >= threshold:
            return result
    return None


def calc_jiaoguan(perf, rules):
    """教管：岗位绩效 = 各类订单绩效量 × 对应提成率。

    S/A/B/C级老师数量、派单量等字段按文档说明仅用于职级晋升/降级判断，
    不直接参与当月工资计算，导入后供主管复核查看。
    """
    r = rules["jiaoguan"]
    lines = []
    settle = (perf["settle_amount"] or 0) * r["settle_rate"]
    score = (perf["score_amount"] or 0) * r["score_rate"]
    vip = (perf["gpa_vip_amount"] or 0) * r["gpa_vip_rate"]
    lines.append({"项目": "结算订单绩效", "金额": settle,
                  "说明": f"{perf['settle_amount'] or 0} × {r['settle_rate']:.2%}"})
    lines.append({"项目": "出分订单绩效", "金额": score,
                  "说明": f"{perf['score_amount'] or 0} × {r['score_rate']:.2%}"})
    if perf["gpa_vip_amount"]:
        lines.append({"项目": "GPA大客户订单绩效", "金额": vip,
                      "说明": f"{perf['gpa_vip_amount']} × {r['gpa_vip_rate']:.2%}"})
    post_perf = settle + score + vip
    return post_perf, 0.0, 0.0, 0.0, lines


def calc_gpa(perf, rules):
    """GPA管家：基础量×单价×消耗系数 + 各类订单单价；Pass/高分为奖励，退单率阶梯扣款。"""
    r = rules["gpa"]
    lines = []
    ratio = perf["consume_ratio"] or 0
    coef = _tier(ratio, r["consume_tiers"])
    if coef is None:
        coef = 0
    base = (perf["base_done"] or 0) * r["base_unit_price"] * coef
    lines.append({"项目": "项目制基础完成绩效", "金额": base,
                  "说明": f"{perf['base_done'] or 0}单 × {r['base_unit_price']}元 × 消耗系数{coef}（消耗完成{ratio:.0%}）"})
    upgrade = (perf["upgrade_orders"] or 0) * r["upgrade_price"]
    scatter = (perf["scatter_orders"] or 0) * r["scatter_price"]
    thesis = (perf["thesis_orders"] or 0) * r["thesis_price"]
    lines.append({"项目": "升级订单绩效", "金额": upgrade,
                  "说明": f"{perf['upgrade_orders'] or 0}单 × {r['upgrade_price']}元"})
    lines.append({"项目": "零散订单绩效", "金额": scatter,
                  "说明": f"{perf['scatter_orders'] or 0}单 × {r['scatter_price']}元"})
    lines.append({"项目": "大论文订单绩效", "金额": thesis,
                  "说明": f"{perf['thesis_orders'] or 0}单 × {r['thesis_price']}元"})
    post_perf = base + upgrade + scatter + thesis

    pass_bonus = (perf["pass_count"] or 0) * r["pass_bonus"]
    high_bonus = (perf["high_score_count"] or 0) * r["high_score_bonus"]
    lines.append({"项目": "基础订单Pass奖励", "金额": pass_bonus,
                  "说明": f"{perf['pass_count'] or 0}单 × {r['pass_bonus']}元"})
    lines.append({"项目": "高分订单奖励", "金额": high_bonus,
                  "说明": f"{perf['high_score_count'] or 0}单 × {r['high_score_bonus']}元"})
    reward = pass_bonus + high_bonus

    deduction = 0.0
    refund = perf["refund_rate"] or 0
    fine = _tier(refund, r["refund_tiers"])
    if fine:
        deduction = float(fine)
        lines.append({"项目": "退单率扣款", "金额": -deduction,
                      "说明": f"退单率{refund:.1%}达到扣款阶梯"})
    return post_perf, 0.0, reward, deduction, lines


def calc_supervisor(perf, rules):
    """主管：个人派单为岗位绩效；新写手使用率/日均派单率/退单率/挂科率达标项为管理绩效；高分为奖励。"""
    r = rules["supervisor"]
    lines = []
    post_perf = (perf["personal_dispatch"] or 0) * r["dispatch_price"]
    lines.append({"项目": "个人派单绩效", "金额": post_perf,
                  "说明": f"{perf['personal_dispatch'] or 0}单 × {r['dispatch_price']}元"})

    mgmt = 0.0
    deduction = 0.0
    nw = perf["new_writer_rate"] or 0
    if nw >= r["new_writer_target"]:
        mgmt += r["new_writer_bonus"]
        lines.append({"项目": "写手招聘使用绩效", "金额": r["new_writer_bonus"],
                      "说明": f"新写手使用率{nw:.1%} ≥ 目标{r['new_writer_target']:.0%}"})
    else:
        lines.append({"项目": "写手招聘使用绩效", "金额": 0,
                      "说明": f"新写手使用率{nw:.1%} 未达目标{r['new_writer_target']:.0%}"})
    dd = perf["daily_dispatch_rate"] or 0
    if dd >= r["daily_dispatch_target"]:
        mgmt += r["daily_dispatch_bonus"]
        lines.append({"项目": "日均派单绩效", "金额": r["daily_dispatch_bonus"],
                      "说明": f"日均派单率{dd:.1%} ≥ 目标{r['daily_dispatch_target']:.0%}"})
    else:
        lines.append({"项目": "日均派单绩效", "金额": 0,
                      "说明": f"日均派单率{dd:.1%} 未达目标{r['daily_dispatch_target']:.0%}"})
    refund = perf["refund_rate"] or 0
    if refund <= r["refund_max"]:
        mgmt += r["refund_bonus"]
        lines.append({"项目": "退单绩效", "金额": r["refund_bonus"],
                      "说明": f"退单率{refund:.1%} ≤ 上限{r['refund_max']:.0%}"})
    else:
        lines.append({"项目": "退单绩效", "金额": 0,
                      "说明": f"退单率{refund:.1%} 超过上限{r['refund_max']:.0%}"})
    fail = perf["fail_rate"] or 0
    if fail <= r["fail_max"]:
        mgmt += r["fail_bonus"]
        lines.append({"项目": "挂科绩效", "金额": r["fail_bonus"],
                      "说明": f"挂科率{fail:.1%} ≤ 上限{r['fail_max']:.0%}"})
    else:
        deduction += r["fail_penalty"]
        lines.append({"项目": "挂科率超标扣款", "金额": -r["fail_penalty"],
                      "说明": f"挂科率{fail:.1%} 超过上限{r['fail_max']:.0%}"})

    reward = (perf["high_score_count"] or 0) * r["high_score_unit"]
    lines.append({"项目": "高分奖励", "金额": reward,
                  "说明": f"高分单数{perf['high_score_count'] or 0} × {r['high_score_unit']}元"
                          f"（高分率{(perf['high_score_rate'] or 0):.1%}）"})
    return post_perf, mgmt, reward, deduction, lines


def calc_attendance(att, base_salary, full_bonus_amount, rules):
    """考勤：返回 (满勤奖, 考勤扣款, 明细行, 异常提示)。

    人事直接导入了「考勤扣款」时优先采用；否则按规则自动计算：
    旷工/请假按日薪×系数，迟到/早退按次扣款。
    """
    lines = []
    flags = []
    if att is None:
        lines.append({"项目": "满勤奖", "金额": 0, "说明": "未导入考勤数据，满勤奖未发放"})
        return 0.0, 0.0, lines, ["缺少考勤数据"]

    r = rules["attendance"]
    full_bonus = 0.0
    if att["is_full"]:
        full_bonus = float(full_bonus_amount)
        lines.append({"项目": "满勤奖", "金额": full_bonus, "说明": "当月满勤"})
    else:
        lines.append({"项目": "满勤奖", "金额": 0, "说明": "未满勤"})

    if att["deduction"] is not None:
        deduction = float(att["deduction"])
        if deduction:
            lines.append({"项目": "考勤扣款", "金额": -deduction, "说明": "人事导入扣款金额"})
        return full_bonus, deduction, lines, flags

    due = att["due_days"] or 0
    daily = base_salary / due if due else 0
    if not due:
        flags.append("应出勤天数为0，无法计算日薪扣款")
    deduction = 0.0
    if att["absent_days"]:
        d = att["absent_days"] * daily * r["absent_factor"]
        deduction += d
        lines.append({"项目": "旷工扣款", "金额": -d,
                      "说明": f"{att['absent_days']}天 × 日薪{daily:.2f} × {r['absent_factor']}"})
    if att["leave_days"]:
        d = att["leave_days"] * daily * r["leave_factor"]
        deduction += d
        lines.append({"项目": "请假扣款", "金额": -d,
                      "说明": f"{att['leave_days']}天 × 日薪{daily:.2f} × {r['leave_factor']}"})
    if att["late_count"]:
        d = att["late_count"] * r["late_fee"]
        deduction += d
        lines.append({"项目": "迟到扣款", "金额": -d,
                      "说明": f"{att['late_count']}次 × {r['late_fee']}元"})
    if att["early_count"]:
        d = att["early_count"] * r["early_fee"]
        deduction += d
        lines.append({"项目": "早退扣款", "金额": -d,
                      "说明": f"{att['early_count']}次 × {r['early_fee']}元"})
    return full_bonus, deduction, lines, flags


POSITION_CALCS = {
    "教管": ("perf_jiaoguan", calc_jiaoguan),
    "GPA管家": ("perf_gpa", calc_gpa),
    "主管": ("perf_supervisor", calc_supervisor),
}


def calc_employee(emp, perf, att, rules):
    """计算单个员工当月工资，返回结果字典。emp/perf/att 为 sqlite Row 或同构 dict。"""
    base_salary = emp["base_salary"] or 0
    lines = [{"项目": "岗位底薪", "金额": base_salary,
              "说明": f"{emp['position']} / {emp['grade']}"}]
    flags = []

    full_bonus, att_deduction, att_lines, att_flags = calc_attendance(
        att, base_salary, emp["full_attendance_bonus"], rules)
    flags.extend(att_flags)

    post_perf = mgmt_perf = reward = perf_deduction = 0.0
    if emp["position"] not in POSITION_CALCS:
        flags.append(f"未知岗位「{emp['position']}」，仅计算底薪与考勤")
    elif perf is None:
        flags.append("缺少绩效数据")
    else:
        _, fn = POSITION_CALCS[emp["position"]]
        post_perf, mgmt_perf, reward, perf_deduction, perf_lines = fn(perf, rules)
        lines.extend(perf_lines)
    lines.extend(att_lines)

    deduction = att_deduction + perf_deduction
    gross = base_salary + full_bonus + post_perf + mgmt_perf + reward - deduction
    return {
        "base_salary": round(base_salary, 2),
        "full_bonus": round(full_bonus, 2),
        "post_perf": round(post_perf, 2),
        "mgmt_perf": round(mgmt_perf, 2),
        "reward": round(reward, 2),
        "deduction": round(deduction, 2),
        "gross": round(gross, 2),
        "lines": [{**l, "金额": round(l["金额"], 2)} for l in lines],
        "flags": flags,
    }
