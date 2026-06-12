"""计算引擎单元测试。"""
import unittest

from app.calc import calc_employee, calc_gpa, calc_jiaoguan, calc_supervisor
from app.rules import DEFAULT_RULES


def emp(position="教管", grade="普通", base=4000, full_bonus=300):
    return {"name": "张三", "position": position, "grade": grade,
            "base_salary": base, "full_attendance_bonus": full_bonus}


def att(is_full=1, due=22, actual=22, late=0, early=0, leave=0, absent=0, deduction=None):
    return {"is_full": is_full, "due_days": due, "actual_days": actual,
            "late_count": late, "early_count": early, "leave_days": leave,
            "absent_days": absent, "deduction": deduction}


class TestJiaoguan(unittest.TestCase):
    def test_commission(self):
        perf = {"settle_amount": 100000, "score_amount": 50000, "gpa_vip_amount": 20000}
        post, mgmt, reward, ded, lines = calc_jiaoguan(perf, DEFAULT_RULES)
        # 100000×2% + 50000×2% + 20000×1% = 2000 + 1000 + 200
        self.assertAlmostEqual(post, 3200)
        self.assertEqual((mgmt, reward, ded), (0, 0, 0))


class TestGpa(unittest.TestCase):
    def test_full_breakdown(self):
        perf = {"base_done": 10, "consume_ratio": 0.85, "upgrade_orders": 3,
                "scatter_orders": 5, "thesis_orders": 2, "pass_count": 8,
                "high_score_count": 2, "refund_rate": 0.06}
        post, mgmt, reward, ded, lines = calc_gpa(perf, DEFAULT_RULES)
        # 基础 10×50×1.0(85%档) + 升级 3×80 + 零散 5×30 + 大论文 2×100 = 500+240+150+200
        self.assertAlmostEqual(post, 1090)
        # 奖励 Pass 8×20 + 高分 2×50 = 260
        self.assertAlmostEqual(reward, 260)
        # 退单率 6% 落在 [5%, 200] 档
        self.assertAlmostEqual(ded, 200)

    def test_consume_tier_top(self):
        perf = {"base_done": 10, "consume_ratio": 1.0, "upgrade_orders": 0,
                "scatter_orders": 0, "thesis_orders": 0, "pass_count": 0,
                "high_score_count": 0, "refund_rate": 0}
        post, *_ = calc_gpa(perf, DEFAULT_RULES)
        self.assertAlmostEqual(post, 10 * 50 * 1.2)


class TestSupervisor(unittest.TestCase):
    def test_all_targets_met(self):
        perf = {"personal_dispatch": 100, "new_writer_rate": 0.25,
                "daily_dispatch_rate": 0.95, "refund_rate": 0.03,
                "fail_rate": 0.02, "high_score_rate": 0.3, "high_score_count": 4}
        post, mgmt, reward, ded, lines = calc_supervisor(perf, DEFAULT_RULES)
        self.assertAlmostEqual(post, 500)        # 100×5
        self.assertAlmostEqual(mgmt, 2000)       # 4项达标 ×500
        self.assertAlmostEqual(reward, 200)      # 4×50
        self.assertAlmostEqual(ded, 0)

    def test_fail_rate_penalty(self):
        perf = {"personal_dispatch": 0, "new_writer_rate": 0, "daily_dispatch_rate": 0,
                "refund_rate": 0.2, "fail_rate": 0.10, "high_score_rate": 0,
                "high_score_count": 0}
        post, mgmt, reward, ded, lines = calc_supervisor(perf, DEFAULT_RULES)
        self.assertAlmostEqual(mgmt, 0)
        self.assertAlmostEqual(ded, 300)


class TestCalcEmployee(unittest.TestCase):
    def test_general_formula(self):
        perf = {"settle_amount": 100000, "score_amount": 50000, "gpa_vip_amount": 0}
        res = calc_employee(emp(), perf, att(), DEFAULT_RULES)
        # 4000 底薪 + 300 满勤 + 3000 绩效
        self.assertAlmostEqual(res["gross"], 7300)
        self.assertEqual(res["flags"], [])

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
        self.assertAlmostEqual(res["gross"], 4000)  # 仅底薪


if __name__ == "__main__":
    unittest.main()
