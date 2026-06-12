"""端到端测试：登录 → 建员工 → Excel 导入 → 工资计算 → 导出。"""
import io
import os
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
        fd, self.db_path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        os.unlink(self.db_path)
        self.app = create_app({"DATABASE": self.db_path, "TESTING": True})
        self.client = self.app.test_client()
        self.client.post("/login", data={"username": "admin", "password": "admin123"})

    def tearDown(self):
        if os.path.exists(self.db_path):
            os.unlink(self.db_path)

    def add_employee(self, name, position, grade="普通", base=4000, dept="产品部"):
        return self.client.post("/employees/new", data={
            "name": name, "department": dept, "position": position, "grade": grade,
            "base_salary": base, "full_attendance_bonus": 300, "active": "1",
        }, follow_redirects=True)

    def upload(self, kind, headers, rows):
        return self.client.post(f"/import/{kind}", data={
            "file": (make_xlsx(headers, rows), "data.xlsx"),
        }, content_type="multipart/form-data")

    def test_full_flow(self):
        self.add_employee("张教管", "教管", "普通", 4000)
        self.add_employee("李管家", "GPA管家", "高级", 5500)
        self.add_employee("王主管", "主管", "主管", 8000)

        rv = self.upload("jiaoguan",
                         ["月份", "员工姓名", "岗位职级", "当月结算订单绩效量", "当月出分订单绩效量"],
                         [["2026-01", "张教管", "写管专员", 100000, 50000]])
        self.assertIn("成功导入 <strong>1</strong> 行", rv.get_data(as_text=True))

        self.upload("gpa",
                    ["月份", "员工姓名", "学年包/毕业无忧基础完成量", "消耗完成比例", "升级订单数量",
                     "零散订单数量", "大论文订单数量", "基础订单Pass数量", "高分订单数量", "退单率"],
                    [["2026-01", "李管家", 10, "85%", 3, 5, 2, 8, 2, "6%"]])

        self.upload("supervisor",
                    ["月份", "员工姓名", "个人派单量", "新写手使用率", "日均派单率",
                     "退单率", "挂科率", "高分率", "高分单数"],
                    [["2026-01", "王主管", 100, "25%", "95%", "3%", "2%", "30%", 4]])

        self.upload("attendance",
                    ["月份", "员工姓名", "应出勤天数", "实际出勤天数", "是否满勤", "缺勤天数"],
                    [["2026-01", "张教管", 22, 22, "是", 0],
                     ["2026-01", "李管家", 22, 22, "是", 0],
                     ["2026-01", "王主管", 22, 20, "否", 2]])

        rv = self.client.post("/salary/calculate", data={"month": "2026-01"},
                              follow_redirects=True)
        html = rv.get_data(as_text=True)
        self.assertIn("共 3 名员工", html)
        # 张教管：4000 + 300 + 3000 = 7300
        self.assertIn("7300.00", html)
        # 李管家：5500 + 300 + 1090 + 260 − 200 = 6950
        self.assertIn("6950.00", html)
        # 王主管：8000 + 0满勤 + 500 + 2000 + 200 − 旷工2×(8000/22)×2 = 9245.45
        self.assertIn("9245.45", html)

        rv = self.client.get("/salary/export?month=2026-01")
        self.assertEqual(rv.status_code, 200)
        wb = load_workbook(io.BytesIO(rv.data))
        ws = wb.active
        self.assertEqual(ws.max_row, 4)  # 表头 + 3人
        names = {ws.cell(row=i, column=2).value for i in range(2, 5)}
        self.assertEqual(names, {"张教管", "李管家", "王主管"})

    def test_import_validation(self):
        rv = self.upload("jiaoguan", ["月份", "员工姓名"], [["2026-01", "张三"]])
        self.assertIn("缺少必填列", rv.get_data(as_text=True))

        rv = self.upload("jiaoguan",
                         ["月份", "员工姓名", "岗位职级", "当月结算订单绩效量", "当月出分订单绩效量"],
                         [["2026-01", "", "写管专员", "abc", 1]])
        html = rv.get_data(as_text=True)
        self.assertIn("第2行", html)
        self.assertIn("员工姓名不能为空", html)

    def test_role_permissions(self):
        # 创建财务账号，财务不能导入绩效、不能执行计算，但可标记状态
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

    def test_login_required(self):
        anon = self.app.test_client()
        rv = anon.get("/salary")
        self.assertEqual(rv.status_code, 302)
        self.assertIn("/login", rv.headers["Location"])


if __name__ == "__main__":
    unittest.main()
