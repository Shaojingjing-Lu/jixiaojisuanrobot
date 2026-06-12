"""端到端测试：登录 → 建员工 → Excel 导入(预览+确认) → 工资计算 → 复核 → 导出。"""
import io
import os
import re
import tempfile
import unittest

from openpyxl import Workbook, load_workbook

from app import create_app


def make_xlsx(headers, rows):
    wb = Workbook()
    ws = wb.active
    ws.append(headers)
    for r in rows:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf


class TestEndToEnd(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self.db_path = os.path.join(self.tmpdir, "salary.db")
        self.app = create_app({"DATABASE": self.db_path, "TESTING": True})
        self.client = self.app.test_client()
        self.client.post("/login", data={"username": "admin", "password": "admin123"})

    def add_employee(self, name, position, grade="普通", base=4500, dept="产品部"):
        return self.client.post("/employees/new", data={
            "name": name, "department": dept, "position": position, "grade": grade,
            "base_salary": base, "full_attendance_bonus": 300, "active": "1",
        }, follow_redirects=True)

    def upload(self, kind, headers, rows, mode="overwrite"):
        """两步导入：上传得到预览 token，再确认导入。返回确认后的页面。"""
        rv = self.client.post(f"/import/{kind}", data={
            "file": (make_xlsx(headers, rows), "data.xlsx"),
        }, content_type="multipart/form-data")
        html = rv.get_data(as_text=True)
        m = re.search(r'name="token" value="(\w+)"', html)
        if not m:
            return rv  # 解析失败，直接返回上传响应供断言
        return self.client.post(f"/import/{kind}/confirm", data={
            "token": m.group(1), "mode": mode, "action": "confirm",
        }, follow_redirects=True)

    def seed_all(self):
        self.add_employee("张教管", "教管", "普通", 4500)
        self.add_employee("李管家", "GPA管家", "普通", 4700)
        self.add_employee("王主管", "主管", "主管", 5700)
        self.upload("jiaoguan",
                    ["月份", "员工姓名", "岗位职级", "当月结算订单绩效量", "当月出分订单绩效量",
                     "GPA大客户订单绩效量"],
                    [["2026-01", "张教管", "写管专员", 20000, 10000, 5000]])
        self.upload("gpa",
                    ["月份", "员工姓名", "学年包/毕业无忧基础完成量", "消耗完成比例", "升级订单数量",
                     "零散订单数量", "大论文订单数量", "基础订单Pass数量", "高分订单数量", "退单率"],
                    [["2026-01", "李管家", 10, "80%", 5, 10, 2, 30, 4, "1%"]])
        self.upload("supervisor",
                    ["月份", "员工姓名", "个人派单量", "新写手使用率", "日均派单率",
                     "退单率", "挂科率", "高分率", "高分单数", "售后责任条数"],
                    [["2026-01", "王主管", 25, "45%", "85%", "0.8%", "1.5%", "5%", 10, 2]])
        self.upload("attendance",
                    ["月份", "员工姓名", "应出勤天数", "实际出勤天数", "是否满勤", "缺勤天数"],
                    [["2026-01", "张教管", 22, 22, "是", 0],
                     ["2026-01", "李管家", 22, 22, "是", 0],
                     ["2026-01", "王主管", 22, 20, "否", 2]])

    def test_full_flow(self):
        self.seed_all()
        rv = self.client.post("/salary/calculate", data={"month": "2026-01"},
                              follow_redirects=True)
        html = rv.get_data(as_text=True)
        self.assertIn("共 3 名员工", html)
        # 张教管：4500 + 300 + (20000−5000)×0.4 = 10800
        self.assertIn("10800.00", html)
        # 李管家：文档第9章示例 = 7280
        self.assertIn("7280.00", html)
        # 王主管：5700 + 200 + 3000 + 200 − (售后40 + 旷工2×(5700/22)×2) = 8023.64
        self.assertIn("8023.64", html)

        rv = self.client.get("/salary/export?month=2026-01&type=detail")
        self.assertEqual(rv.status_code, 200)
        wb = load_workbook(io.BytesIO(rv.data))
        ws = wb.active
        self.assertEqual(ws.max_row, 4)  # 表头 + 3人
        names = {ws.cell(row=i, column=2).value for i in range(2, 5)}
        self.assertEqual(names, {"张教管", "李管家", "王主管"})

        # 财务发薪表 / 异常数据表
        rv = self.client.get("/salary/export?month=2026-01&type=payroll")
        self.assertEqual(rv.status_code, 200)
        rv = self.client.get("/salary/export?month=2026-01&type=abnormal")
        ws = load_workbook(io.BytesIO(rv.data)).active
        self.assertEqual(ws.max_row, 1)  # 数据齐全，无异常行

    def test_review_adjust_and_lock(self):
        self.seed_all()
        self.client.post("/salary/calculate", data={"month": "2026-01"})
        # 取任意一条结果id
        rv = self.client.get("/salary?month=2026-01")
        ids = re.findall(r"/salary/(\d+)\"", rv.get_data(as_text=True))
        self.assertTrue(ids)
        rid = ids[0]

        # 手动调整需填原因
        rv = self.client.post(f"/salary/{rid}/adjust", data={"adjustment": "-100"},
                              follow_redirects=True)
        self.assertIn("必须填写调整原因", rv.get_data(as_text=True))
        rv = self.client.post(f"/salary/{rid}/adjust",
                              data={"adjustment": "-100", "adjustment_reason": "复核扣减"},
                              follow_redirects=True)
        self.assertIn("人工调整", rv.get_data(as_text=True))

        # 标记已核算后锁定，批量重算跳过并保留状态
        self.client.post("/salary/mark", data={
            "month": "2026-01", "status": "已核算", "result_id": rid})
        rv = self.client.post("/salary/calculate", data={"month": "2026-01"},
                              follow_redirects=True)
        self.assertIn("锁定跳过", rv.get_data(as_text=True))
        rv = self.client.get(f"/salary/{rid}")
        self.assertIn("已核算", rv.get_data(as_text=True))

    def test_duplicate_import_modes(self):
        self.add_employee("张教管", "教管")
        headers = ["月份", "员工姓名", "岗位职级", "当月结算订单绩效量", "当月出分订单绩效量"]
        self.upload("jiaoguan", headers, [["2026-01", "张教管", "写管专员", 10000, 0]])
        # 跳过模式不覆盖
        rv = self.upload("jiaoguan", headers, [["2026-01", "张教管", "写管专员", 99999, 0]],
                         mode="skip")
        self.assertIn("跳过已存在记录 1 行", rv.get_data(as_text=True))
        # 覆盖模式生效
        rv = self.upload("jiaoguan", headers, [["2026-01", "张教管", "写管专员", 99999, 0]])
        self.assertIn("成功导入 1 行", rv.get_data(as_text=True))

    def test_import_preview_warnings(self):
        # 未登记员工 + 负数金额警告出现在预览页
        rv = self.client.post("/import/jiaoguan", data={
            "file": (make_xlsx(
                ["月份", "员工姓名", "岗位职级", "当月结算订单绩效量", "当月出分订单绩效量"],
                [["2026-01", "无名氏", "写管专员", -5, 0]]), "d.xlsx"),
        }, content_type="multipart/form-data")
        html = rv.get_data(as_text=True)
        self.assertIn("未在员工信息中登记", html)
        self.assertIn("负数金额", html)
        self.assertIn("确认导入", html)

    def test_import_validation(self):
        rv = self.client.post("/import/jiaoguan", data={
            "file": (make_xlsx(["月份", "员工姓名"], [["2026-01", "张三"]]), "d.xlsx"),
        }, content_type="multipart/form-data")
        self.assertIn("缺少必填列", rv.get_data(as_text=True))

        rv = self.client.post("/import/jiaoguan", data={
            "file": (make_xlsx(
                ["月份", "员工姓名", "岗位职级", "当月结算订单绩效量", "当月出分订单绩效量"],
                [["2026-01", "", "写管专员", "abc", 1]]), "d.xlsx"),
        }, content_type="multipart/form-data")
        html = rv.get_data(as_text=True)
        self.assertIn("第2行", html)
        self.assertIn("员工姓名不能为空", html)

    def test_role_permissions(self):
        self.client.post("/users/create", data={
            "username": "cw", "password": "pw", "role": "finance", "department": ""})
        fin = self.app.test_client()
        fin.post("/login", data={"username": "cw", "password": "pw"})
        rv = fin.get("/import/jiaoguan", follow_redirects=True)
        self.assertIn("无权", rv.get_data(as_text=True))
        rv = fin.post("/salary/calculate", data={"month": "2026-01"}, follow_redirects=True)
        self.assertIn("无权", rv.get_data(as_text=True))
        rv = fin.get("/employees", follow_redirects=True)
        self.assertIn("无权", rv.get_data(as_text=True))
        # 财务不能解锁（标记待复核）
        rv = fin.post("/salary/mark", data={
            "month": "2026-01", "status": "待复核", "result_id": "1"}, follow_redirects=True)
        self.assertIn("无权标记", rv.get_data(as_text=True))

    def test_login_required(self):
        anon = self.app.test_client()
        rv = anon.get("/salary")
        self.assertEqual(rv.status_code, 302)
        self.assertIn("/login", rv.headers["Location"])


if __name__ == "__main__":
    unittest.main()
