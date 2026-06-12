"""计算引擎单元测试（对照开发文档第 6 章规则）。"""
import copy
import unittest

from app.calc import calc_employee, calc_gpa, calc_jiaoguan, calc_supervisor
from app.rules import DEFAULT_RULES


def emp(position="教管", grade="普通", base=4500, full_bonus=300):
    return {"name": "张三", "position": position, "grade": grade,
            "base_salary": base, "full_attendance_bonus": full_bonus}


def att(is_full=1, due=22, actual=22, late=0, early=0, leave=0, absent=0, deduction=None):
    return {"is_full": is_full, "due_days": due, "actual_days": actual,
            "late_count": late, "early_count": early, "leave_days": leave,
            "absent_days": absent, "deduction": deduction}


def sup_perf(**kw):
    base = {"personal_dispatch": 0, "new_writer_rate": 0, "daily_dispatch_rate": 0,
            "refund_rate": 0, "fail_rate": 0, "high_score_rate": 0,
            "high_score_count": 0, "after_sale_count": 0}
    base.update(kw)
    return base


class TestJiaoguan(unittest.TestCase):
    """6.2.3-6.2.5：绩效量 = 结算×80% + 出分×20% + 大客户×40%，
    教管绩效 = (绩效量 − 5000) × 阶梯系数。"""

    def calc(self, settle, score, vip=0):
        perf = {"settle_amount": settle, "score_amount": score, "gpa_vip_amount": vip}
        return calc_jiaoguan(perf, DEFAULT_RULES)[0]

    def test_below_threshold_zero(self):
        # 量 = 4000×0.8 + 5000×0.2 = 4200 < 5000 → 0
        self.assertAlmostEqual(self.calc(4000, 5000), 0)

    def test_tier_04(self):
        # 量 = 20000×0.8 + 10000×0.2 + 5000×0.4 = 20000 → 系数0.4 → 15000×0.4
        self.assertAlmostEqual(self.calc(20000, 10000, 5000), 6000)

    def test_tier_05(self):
        # 量 = 50000×0.8 = 40000 → 系数0.5 → 35000×0.5
        self.assertAlmostEqual(self.calc(50000, 0), 17500)

    def test_tier_01(self):
        # 量 = 10000×0.8 = 8000 → 系数0.1 → 3000×0.1
        self.assertAlmostEqual(self.calc(10000, 0), 300)


class TestGpa(unittest.TestCase):
    """6.3：项目160/个（消耗≥80%）、升级40、零散超10单计价、大论文50、Pass10、高分20。"""

    def doc_example_perf(self):
        return {"base_done": 10, "consume_ratio": 0.8, "upgrade_orders": 5,
                "scatter_orders": 12, "thesis_orders": 2, "pass_count": 30,
                "high_score_count": 4, "refund_rate": 0.01}

    def test_doc_example(self):
        # 文档第9章示例：1600 + 200 + 100 = 1900 岗位绩效；Pass 300 + 高分 80 = 380 奖励
        post, mgmt, reward, ded, _ = calc_gpa(self.doc_example_perf(), DEFAULT_RULES)
        self.assertAlmostEqual(post, 1900)
        self.assertAlmostEqual(reward, 380)
        self.assertAlmostEqual(ded, 0)

    def test_consume_below_threshold(self):
        perf = self.doc_example_perf()
        perf["consume_ratio"] = 0.79
        post, *_ = calc_gpa(perf, DEFAULT_RULES)
        self.assertAlmostEqual(post, 300)  # 项目绩效0，仅升级200+大论文100

    def test_scatter_price_configurable(self):
        rules = copy.deepcopy(DEFAULT_RULES)
        rules["gpa"]["scatter_price"] = 30
        post, *_ = calc_gpa(self.doc_example_perf(), rules)
        self.assertAlmostEqual(post, 1900 + (12 - 10) * 30)


class TestSupervisor(unittest.TestCase):
    """6.4：个人派单、写手招聘、日均派单、退单、挂科、高分奖励、售后扣款。"""

    def test_all_items(self):
        perf = sup_perf(personal_dispatch=25, new_writer_rate=0.45,
                        daily_dispatch_rate=0.85, refund_rate=0.008, fail_rate=0.015,
                        high_score_rate=0.05, high_score_count=10, after_sale_count=2)
        post, mgmt, reward, ded, _ = calc_supervisor(perf, DEFAULT_RULES)
        self.assertAlmostEqual(post, 200)                  # 派单≥20单
        # 写手300 + 日均500×100% + 退单800×150% + 挂科1000(≤2%)
        self.assertAlmostEqual(mgmt, 300 + 500 + 1200 + 1000)
        self.assertAlmostEqual(reward, 10 * 20)            # 高分率5% → 20元/单
        self.assertAlmostEqual(ded, 2 * 20)                # 售后责任 2条×20

    def test_dispatch_below_target(self):
        post, *_ = calc_supervisor(sup_perf(personal_dispatch=19), DEFAULT_RULES)
        self.assertAlmostEqual(post, 0)

    def test_refund_zero_band(self):
        # 2% < 退单率 ≤ 3% → 退单绩效0，无扣款；高分奖励照发（退单率<3%）
        perf = sup_perf(refund_rate=0.025, fail_rate=0.05,
                        high_score_rate=0.03, high_score_count=5)
        post, mgmt, reward, ded, _ = calc_supervisor(perf, DEFAULT_RULES)
        # 退单0 + 挂科>4%为0 + 写手未达标；日均派单率<70%仍按60%发300（文档6.4.4）
        self.assertAlmostEqual(mgmt, 300)
        self.assertAlmostEqual(reward, 5 * 10)  # 高分率3% → 10元/单
        self.assertAlmostEqual(ded, 0)

    def test_refund_penalty_blocks_high_score(self):
        perf = sup_perf(refund_rate=0.035, high_score_rate=0.10, high_score_count=10)
        post, mgmt, reward, ded, _ = calc_supervisor(perf, DEFAULT_RULES)
        self.assertAlmostEqual(ded, 500)   # 退单率>3% 扣500
        self.assertAlmostEqual(reward, 0)  # 退单率≥3% 高分奖励为0

    def test_refund_tiers(self):
        for rate, expect in [(0.018, 800 * 0.6), (0.012, 800), (0.005, 800 * 1.5)]:
            _, mgmt, *_ = calc_supervisor(sup_perf(refund_rate=rate), DEFAULT_RULES)
            # 退单 + 挂科率0→1000 + 日均派单率<70%→300
            self.assertAlmostEqual(mgmt, expect + 1000 + 300, msg=f"退单率{rate}")

    def test_fail_tiers(self):
        for rate, expect in [(0.01, 1000), (0.025, 200), (0.035, 120), (0.05, 0)]:
            perf = sup_perf(fail_rate=rate, refund_rate=0.025)  # 退单0发放不干扰
            _, mgmt, *_ = calc_supervisor(perf, DEFAULT_RULES)
            # 挂科 + 日均派单率<70%→300
            self.assertAlmostEqual(mgmt, expect + 300, msg=f"挂科率{rate}")

    def test_daily_dispatch_tiers(self):
        for rate, expect in [(0.95, 500), (0.85, 500), (0.75, 400), (0.65, 300)]:
            perf = sup_perf(daily_dispatch_rate=rate, refund_rate=0.025, fail_rate=0.05)
            _, mgmt, *_ = calc_supervisor(perf, DEFAULT_RULES)
            self.assertAlmostEqual(mgmt, expect, msg=f"日均派单率{rate}")


class TestCalcEmployee(unittest.TestCase):
    def test_general_formula(self):
        perf = {"settle_amount": 20000, "score_amount": 10000, "gpa_vip_amount": 5000}
        res = calc_employee(emp(), perf, att(), DEFAULT_RULES)
        # 4500 底薪 + 300 满勤 + 6000 教管绩效
        self.assertAlmostEqual(res["gross"], 10800)
        self.assertEqual(res["flags"], [])

    def test_doc_gpa_example_final_salary(self):
        # 文档第9章示例：final_salary = 7280
        perf = {"base_done": 10, "consume_ratio": 0.8, "upgrade_orders": 5,
                "scatter_orders": 10, "thesis_orders": 2, "pass_count": 30,
                "high_score_count": 4, "refund_rate": 0.01}
        res = calc_employee(emp(position="GPA管家", base=4700), perf, att(), DEFAULT_RULES)
        self.assertAlmostEqual(res["gross"], 7280)

    def test_attendance_auto_deduction(self):
        perf = {"settle_amount": 0, "score_amount": 0, "gpa_vip_amount": 0}
        a = att(is_full=0, due=20, actual=17, late=2, leave=1, absent=2)
        res = calc_employee(emp(base=4000), perf, a, DEFAULT_RULES)
        # 日薪200：旷工 2×200×2=800，请假 1×200=200，迟到 2×20=40
        self.assertAlmostEqual(res["deduction"], 1040)
        self.assertAlmostEqual(res["full_bonus"], 0)
        self.assertAlmostEqual(res["gross"], 4000 - 1040)

    def test_hr_imported_deduction_wins(self):
        perf = {"settle_amount": 0, "score_amount": 0, "gpa_vip_amount": 0}
        a = att(is_full=0, due=20, absent=5, deduction=123.45)
        res = calc_employee(emp(), perf, a, DEFAULT_RULES)
        self.assertAlmostEqual(res["deduction"], 123.45)

    def test_missing_data_flagged(self):
        res = calc_employee(emp(), None, None, DEFAULT_RULES)
        self.assertIn("缺少绩效数据", res["flags"])
        self.assertIn("缺少考勤数据", res["flags"])
        self.assertAlmostEqual(res["gross"], 4500)  # 仅底薪，满勤奖不发

    def test_manual_adjustment(self):
        res = calc_employee(emp(), None, att(), DEFAULT_RULES,
                            adjustment=-200, adjustment_reason="复核扣减")
        self.assertAlmostEqual(res["gross"], 4500 + 300 - 200)
        self.assertTrue(any(l["项目"] == "人工调整" for l in res["lines"]))


if __name__ == "__main__":
    unittest.main()
