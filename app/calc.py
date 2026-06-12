"""工资计算引擎（开发文档第 6 章）。

通用公式（6.1）：
    应发工资 = 岗位底薪 + 满勤奖 + 岗位绩效 + 管理绩效 + 奖励 - 扣款

每个计算函数返回 (岗位绩效, 管理绩效, 奖励, 扣款, 明细行列表)，
明细行为 {"项目": ..., "金额": ..., "说明": ...}，按文档第 9 章要求
随结果保存，便于复核、追责与规则调整后重算。
"""


def _tier_floor(value, tiers):
    """[下限, 结果] 阶梯，从下限高到低取首个 value >= 下限 的结果。"""
    for threshold, result in sorted(tiers, key=lambda t: -t[0]):
        if value >= threshold:
            return result
    return None


def calc_jiaoguan(perf, rules):
    """6.2 教管：绩效量 = 结算×80% + 出分×20% + GPA大客户×40%，
    教管绩效 = (总绩效量 - 5000) × 阶梯提成系数，绩效量 < 5000 则为 0。
    老师等级数量、派单量仅用于职级晋升/降级判断，不参与计薪。
    """
    r = rules["jiaoguan"]
    settle = perf["settle_amount"] or 0
    score = perf["score_amount"] or 0
    vip = perf["gpa_vip_amount"] or 0
    total = settle * r["settle_weight"] + score * r["score_weight"] + vip * r["gpa_vip_weight"]
    coef = _tier_floor(total, r["commission_tiers"]) or 0
    perf_amount = max(total - r["deduct_base"], 0) * coef
    lines = [{
        "项目": "教管总绩效量", "金额": 0,
        "说明": f"结算{settle}×{r['settle_weight']:.0%} + 出分{score}×{r['score_weight']:.0%}"
                f" + 大客户{vip}×{r['gpa_vip_weight']:.0%} = {total:.2f}",
    }, {
        "项目": "教管绩效", "金额": perf_amount,
        "说明": (f"(绩效量{total:.2f} − {r['deduct_base']}) × 提成系数{coef}"
                 if total >= r["deduct_base"]
                 else f"绩效量{total:.2f} 未达 {r['deduct_base']}，绩效为0"),
    }]
    return perf_amount, 0.0, 0.0, 0.0, lines


def calc_gpa(perf, rules):
    """6.3 GPA管家：项目绩效（消耗达标按 50+90+20 元/个）+ 升级 + 零散超基础量
    + 大论文，Pass 与高分计入奖励。
    """
    r = rules["gpa"]
    lines = []
    unit = r["project_plan_price"] + r["project_follow_price"] + r["project_finish_price"]
    ratio = perf["consume_ratio"] or 0
    count = perf["base_done"] or 0
    if ratio >= r["consume_threshold"]:
        project = count * unit
        lines.append({"项目": "学年包/毕业无忧项目绩效", "金额": project,
                      "说明": f"{count}个 × (计划书{r['project_plan_price']}+跟进{r['project_follow_price']}"
                              f"+收尾{r['project_finish_price']})元，消耗完成{ratio:.0%}达标"})
    else:
        project = 0
        lines.append({"项目": "学年包/毕业无忧项目绩效", "金额": 0,
                      "说明": f"消耗完成{ratio:.0%} 未达 {r['consume_threshold']:.0%}，项目绩效为0"})

    upgrade = (perf["upgrade_orders"] or 0) * r["upgrade_price"]
    lines.append({"项目": "升级订单绩效", "金额": upgrade,
                  "说明": f"{perf['upgrade_orders'] or 0}单 × {r['upgrade_price']}元"})

    scatter_over = max((perf["scatter_orders"] or 0) - r["scatter_base"], 0)
    scatter = scatter_over * r["scatter_price"]
    lines.append({"项目": "零散订单绩效", "金额": scatter,
                  "说明": f"max({perf['scatter_orders'] or 0} − 基础量{r['scatter_base']}, 0)"
                          f" = {scatter_over}单 × {r['scatter_price']}元"})

    thesis = (perf["thesis_orders"] or 0) * r["thesis_price"]
    lines.append({"项目": "大论文绩效", "金额": thesis,
                  "说明": f"{perf['thesis_orders'] or 0}单 × {r['thesis_price']}元"})
    post_perf = project + upgrade + scatter + thesis

    pass_bonus = (perf["pass_count"] or 0) * r["pass_price"]
    high_bonus = (perf["high_score_count"] or 0) * r["high_score_price"]
    lines.append({"项目": "基础订单Pass绩效", "金额": pass_bonus,
                  "说明": f"{perf['pass_count'] or 0}单 × {r['pass_price']}元"})
    lines.append({"项目": "高分绩效", "金额": high_bonus,
                  "说明": f"{perf['high_score_count'] or 0}单 × {r['high_score_price']}元"})
    return post_perf, 0.0, pass_bonus + high_bonus, 0.0, lines


def calc_supervisor(perf, rules):
    """6.4 主管：个人派单为岗位绩效；写手招聘/日均派单/退单/挂科为管理绩效；
    高分奖励（以退单率<3%为前提）为奖励；退单率超标与售后责任为扣款。
    """
    r = rules["supervisor"]
    lines = []
    deduction = 0.0

    # 6.4.2 个人派单绩效
    dispatch = perf["personal_dispatch"] or 0
    post_perf = float(r["dispatch_bonus"]) if dispatch >= r["dispatch_target"] else 0.0
    lines.append({"项目": "个人派单绩效", "金额": post_perf,
                  "说明": f"派单{dispatch}单，达到{r['dispatch_target']}单发{r['dispatch_bonus']}元"
                          if post_perf else
                          f"派单{dispatch}单，未达{r['dispatch_target']}单"})

    mgmt = 0.0
    # 6.4.3 写手招聘使用绩效
    nw = perf["new_writer_rate"] or 0
    nw_amount = float(r["new_writer_bonus"]) if nw >= r["new_writer_target"] else 0.0
    mgmt += nw_amount
    lines.append({"项目": "写手招聘使用绩效", "金额": nw_amount,
                  "说明": f"新写手使用率{nw:.1%}，达标线{r['new_writer_target']:.0%}"})

    # 6.4.4 日均派单率绩效
    dd = perf["daily_dispatch_rate"] or 0
    dd_ratio = _tier_floor(dd, r["daily_dispatch_tiers"]) or 0
    dd_amount = r["daily_dispatch_full"] * dd_ratio
    mgmt += dd_amount
    lines.append({"项目": "日均派单绩效", "金额": dd_amount,
                  "说明": f"日均派单率{dd:.1%}，发放比例{dd_ratio:.0%}（满额{r['daily_dispatch_full']}元）"})

    # 6.4.5 退单绩效
    refund = perf["refund_rate"] or 0
    if refund > r["refund_penalty_over"]:
        deduction += r["refund_penalty"]
        lines.append({"项目": "退单绩效", "金额": -r["refund_penalty"],
                      "说明": f"退单率{refund:.2%} 超过{r['refund_penalty_over']:.0%}，扣{r['refund_penalty']}元"})
    elif refund > r["refund_zero_over"]:
        lines.append({"项目": "退单绩效", "金额": 0,
                      "说明": f"退单率{refund:.2%} 超过{r['refund_zero_over']:.0%}，发放0"})
    else:
        ratio = _tier_floor(refund, r["refund_tiers"]) or 0
        amount = r["refund_full"] * ratio
        mgmt += amount
        lines.append({"项目": "退单绩效", "金额": amount,
                      "说明": f"退单率{refund:.2%}，发放比例{ratio:.0%}（满额{r['refund_full']}元）"})

    # 6.4.6 挂科绩效
    fail = perf["fail_rate"] or 0
    if fail <= r["fail_top_max"]:
        fail_amount = float(r["fail_top_amount"])
        note = f"挂科率{fail:.2%} ≤ {r['fail_top_max']:.0%}，发{r['fail_top_amount']}元"
    else:
        ratio = None
        for max_rate, tier_ratio in sorted(r["fail_tiers"], key=lambda t: t[0]):
            if fail <= max_rate:
                ratio = tier_ratio
                break
        fail_amount = r["fail_full"] * ratio if ratio is not None else 0.0
        note = (f"挂科率{fail:.2%}，发放比例{ratio:.0%}（满额{r['fail_full']}元）"
                if ratio is not None else f"挂科率{fail:.2%} 超出阶梯，发放0")
    mgmt += fail_amount
    lines.append({"项目": "挂科绩效", "金额": fail_amount, "说明": note})

    # 6.4.7 高分奖励：退单率低于3%才发放
    high_count = perf["high_score_count"] or 0
    high_rate = perf["high_score_rate"] or 0
    if refund < r["high_score_refund_gate"]:
        unit = _tier_floor(high_rate, r["high_score_tiers"]) or 0
        reward = high_count * unit
        lines.append({"项目": "高分奖励", "金额": reward,
                      "说明": f"高分率{high_rate:.1%}对应{unit}元/单 × {high_count}单"})
    else:
        reward = 0.0
        lines.append({"项目": "高分奖励", "金额": 0,
                      "说明": f"退单率{refund:.2%} 不低于{r['high_score_refund_gate']:.0%}，高分奖励为0"})

    # 6.4.5 产品部责任售后扣款
    after_sale = perf["after_sale_count"] or 0
    if after_sale:
        fee = after_sale * r["after_sale_fee"]
        deduction += fee
        lines.append({"项目": "售后责任扣款", "金额": -fee,
                      "说明": f"产品部责任售后{after_sale}条 × {r['after_sale_fee']}元"})
    return post_perf, mgmt, reward, deduction, lines


def calc_attendance(att, base_salary, full_bonus_amount, rules):
    """考勤：返回 (满勤奖, 考勤扣款, 明细行, 异常提示)。

    文档第 10 章：考勤数据缺失时默认不发满勤奖并提示异常。
    人事直接导入了「考勤扣款」时优先采用；否则按规则自动计算。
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


def calc_employee(emp, perf, att, rules, adjustment=0.0, adjustment_reason=""):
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

    adjustment = float(adjustment or 0)
    if adjustment:
        lines.append({"项目": "人工调整", "金额": adjustment,
                      "说明": adjustment_reason or "复核时手动调整"})

    deduction = att_deduction + perf_deduction
    gross = base_salary + full_bonus + post_perf + mgmt_perf + reward - deduction + adjustment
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
