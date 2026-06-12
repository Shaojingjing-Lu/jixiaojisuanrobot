"""Excel 导入解析、模板生成与工资表导出（openpyxl）。"""
import io
from datetime import date, datetime

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

# 列定义：(Excel表头, 数据库字段, 类型, 是否必填)
# 类型：month 月份 / str 文本 / num 数值 / pct 百分比(存0~1) / bool 是否
IMPORT_SPECS = {
    "jiaoguan": {
        "title": "教管绩效数据",
        "table": "perf_jiaoguan",
        "roles": ("admin", "supervisor"),
        "columns": [
            ("月份", "month", "month", True),
            ("员工姓名", "employee_name", "str", True),
            ("岗位职级", "grade", "str", True),
            ("当月结算订单绩效量", "settle_amount", "num", True),
            ("当月出分订单绩效量", "score_amount", "num", True),
            ("GPA大客户订单绩效量", "gpa_vip_amount", "num", False),
            ("S级及以上老师数量", "s_teachers", "num", False),
            ("A级老师数量", "a_teachers", "num", False),
            ("B/C级老师数量", "bc_teachers", "num", False),
            ("当月派单量", "dispatch_count", "num", False),
            ("部门平均派单量", "dept_avg_dispatch", "num", False),
            ("备注", "note", "str", False),
        ],
    },
    "gpa": {
        "title": "GPA管家绩效数据",
        "table": "perf_gpa",
        "roles": ("admin", "supervisor"),
        "columns": [
            ("月份", "month", "month", True),
            ("员工姓名", "employee_name", "str", True),
            ("学年包/毕业无忧基础完成量", "base_done", "num", True),
            ("消耗完成比例", "consume_ratio", "pct", True),
            ("升级订单数量", "upgrade_orders", "num", True),
            ("零散订单数量", "scatter_orders", "num", True),
            ("大论文订单数量", "thesis_orders", "num", True),
            ("基础订单Pass数量", "pass_count", "num", True),
            ("高分订单数量", "high_score_count", "num", True),
            ("退单率", "refund_rate", "pct", False),
            ("备注", "note", "str", False),
        ],
    },
    "supervisor": {
        "title": "主管绩效数据",
        "table": "perf_supervisor",
        "roles": ("admin", "supervisor"),
        "columns": [
            ("月份", "month", "month", True),
            ("员工姓名", "employee_name", "str", True),
            ("个人派单量", "personal_dispatch", "num", True),
            ("新写手使用率", "new_writer_rate", "pct", True),
            ("日均派单率", "daily_dispatch_rate", "pct", True),
            ("退单率", "refund_rate", "pct", True),
            ("挂科率", "fail_rate", "pct", True),
            ("高分率", "high_score_rate", "pct", True),
            ("高分单数", "high_score_count", "num", True),
            ("售后责任条数", "after_sale_count", "num", False),
            ("备注", "note", "str", False),
        ],
    },
    "attendance": {
        "title": "考勤数据",
        "table": "attendance",
        "roles": ("admin", "hr"),
        "columns": [
            ("月份", "month", "month", True),
            ("员工姓名", "employee_name", "str", True),
            ("应出勤天数", "due_days", "num", True),
            ("实际出勤天数", "actual_days", "num", True),
            ("迟到次数", "late_count", "num", False),
            ("早退次数", "early_count", "num", False),
            ("请假天数", "leave_days", "num", False),
            ("缺勤天数", "absent_days", "num", False),
            ("是否满勤", "is_full", "bool", True),
            ("考勤扣款", "deduction", "num", False),
            ("备注", "note", "str", False),
        ],
    },
}


def _parse_month(value):
    if value is None or value == "":
        return None
    if isinstance(value, (datetime, date)):
        return f"{value.year:04d}-{value.month:02d}"
    s = str(value).strip().replace("/", "-").replace(".", "-").replace("年", "-").replace("月", "")
    parts = [p for p in s.split("-") if p]
    if len(parts) >= 2 and parts[0].isdigit() and parts[1].isdigit():
        return f"{int(parts[0]):04d}-{int(parts[1]):02d}"
    return None


def _parse_pct(value):
    if value is None or value == "":
        return None
    if isinstance(value, str):
        s = value.strip().replace("％", "%")
        if s.endswith("%"):
            return float(s[:-1]) / 100
        value = float(s)
    value = float(value)
    # Excel 百分比格式单元格读出为 0~1；手填 “80” 视为 80%
    return value / 100 if value > 1 else value


def _parse_bool(value):
    if value is None or value == "":
        return None
    s = str(value).strip()
    return 1 if s in ("是", "1", "Y", "y", "TRUE", "True", "true", "满勤") else 0


def parse_import(kind, file_stream):
    """解析上传的 Excel，返回 (有效行列表, 错误信息列表)。按表头名匹配列，不依赖列顺序。"""
    spec = IMPORT_SPECS[kind]
    wb = load_workbook(file_stream, data_only=True)
    ws = wb.active
    headers = {}
    for idx, cell in enumerate(ws[1]):
        if cell.value is not None:
            headers[str(cell.value).strip()] = idx

    missing = [h for h, f, t, req in spec["columns"] if req and h not in headers]
    if missing:
        return [], [f"缺少必填列：{'、'.join(missing)}"]

    rows, errors = [], []
    for row_idx, row in enumerate(ws.iter_rows(min_row=2, values_only=True), start=2):
        if all(v is None or str(v).strip() == "" for v in row):
            continue
        record, row_errors = {}, []
        for header, field, ftype, required in spec["columns"]:
            raw = row[headers[header]] if header in headers and headers[header] < len(row) else None
            try:
                if ftype == "month":
                    val = _parse_month(raw)
                    if raw not in (None, "") and val is None:
                        row_errors.append(f"{header}「{raw}」格式无效")
                elif ftype == "num":
                    val = float(str(raw).strip()) if raw not in (None, "") else None
                elif ftype == "pct":
                    val = _parse_pct(raw)
                elif ftype == "bool":
                    val = _parse_bool(raw)
                else:
                    val = str(raw).strip() if raw not in (None, "") else ""
            except (ValueError, TypeError):
                row_errors.append(f"{header}「{raw}」无法解析为数值")
                val = None
            if required and val in (None, ""):
                row_errors.append(f"{header}不能为空")
            record[field] = val
        if row_errors:
            errors.append(f"第{row_idx}行：{'；'.join(row_errors)}")
        else:
            rows.append(record)
    return rows, errors


def find_duplicates(db, kind, rows):
    """返回库中已存在的 (月份, 员工姓名) 集合，用于导入前提示覆盖/跳过。"""
    spec = IMPORT_SPECS[kind]
    dups = set()
    for r in rows:
        hit = db.execute(
            f"SELECT 1 FROM {spec['table']} WHERE month = ? AND employee_name = ?",
            (r["month"], r["employee_name"])).fetchone()
        if hit:
            dups.add((r["month"], r["employee_name"]))
    return dups


def save_import(db, kind, rows, overwrite=True):
    """写入导入数据。overwrite=True 时同 (月份, 员工姓名) 覆盖，否则跳过已存在记录。
    返回 (写入行数, 跳过行数)。"""
    spec = IMPORT_SPECS[kind]
    fields = [f for _, f, _, _ in spec["columns"]]
    placeholders = ",".join("?" * len(fields))
    if overwrite:
        sql = (f"INSERT INTO {spec['table']} ({','.join(fields)}) VALUES ({placeholders}) "
               f"ON CONFLICT(month, employee_name) DO UPDATE SET "
               + ",".join(f"{f}=excluded.{f}" for f in fields
                          if f not in ("month", "employee_name")))
    else:
        sql = (f"INSERT INTO {spec['table']} ({','.join(fields)}) VALUES ({placeholders}) "
               "ON CONFLICT(month, employee_name) DO NOTHING")
    saved = 0
    for r in rows:
        cur = db.execute(sql, [r[f] for f in fields])
        saved += 1 if cur.rowcount else 0
    db.commit()
    return saved, len(rows) - saved


HEADER_FILL = PatternFill("solid", fgColor="4472C4")
HEADER_FONT = Font(color="FFFFFF", bold=True)


def _style_header(ws):
    for cell in ws[1]:
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
    for idx, cell in enumerate(ws[1], start=1):
        ws.column_dimensions[get_column_letter(idx)].width = max(14, len(str(cell.value)) * 2 + 4)


def build_template(kind):
    """生成导入模板（含示例行），返回 BytesIO。"""
    spec = IMPORT_SPECS[kind]
    wb = Workbook()
    ws = wb.active
    ws.title = spec["title"]
    ws.append([h for h, _, _, _ in spec["columns"]])
    _style_header(ws)
    sample = {"month": "2026-01", "str": "张三", "num": 0, "pct": "80%", "bool": "是"}
    ws.append([sample["month"] if t == "month" else ("张三" if f == "employee_name" else sample.get(t, ""))
               for _, f, t, _ in spec["columns"]])
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf


# 文档 7.8：支持导出 工资明细表 / 财务发薪表 / 人事工资核对表 / 异常数据表
SALARY_EXPORT_TYPES = {
    "detail": {
        "title": "工资明细表",
        "columns": [
            ("月份", "month"), ("员工姓名", "employee_name"), ("部门", "department"),
            ("岗位", "position"), ("岗位职级", "grade"), ("岗位底薪", "base_salary"),
            ("满勤奖", "full_bonus"), ("岗位绩效", "post_perf"), ("管理绩效", "mgmt_perf"),
            ("奖励", "reward"), ("扣款", "deduction"), ("人工调整", "adjustment"),
            ("调整原因", "adjustment_reason"), ("应发工资", "gross"),
            ("异常提示", "flags"), ("状态", "status"),
        ],
    },
    "payroll": {
        "title": "财务发薪表",
        "columns": [
            ("月份", "month"), ("员工姓名", "employee_name"), ("部门", "department"),
            ("岗位", "position"), ("应发工资", "gross"), ("状态", "status"),
        ],
    },
    "hr": {
        "title": "人事工资核对表",
        "columns": [
            ("月份", "month"), ("员工姓名", "employee_name"), ("部门", "department"),
            ("岗位", "position"), ("岗位底薪", "base_salary"), ("满勤奖", "full_bonus"),
            ("扣款", "deduction"), ("应发工资", "gross"), ("异常提示", "flags"),
            ("状态", "status"),
        ],
    },
    "abnormal": {
        "title": "异常数据表",
        "columns": [
            ("月份", "month"), ("员工姓名", "employee_name"), ("部门", "department"),
            ("岗位", "position"), ("应发工资", "gross"), ("异常提示", "flags"),
            ("状态", "status"),
        ],
    },
}


def export_salary(results, export_type="detail"):
    """导出工资核算结果，返回 (BytesIO, 表名)。results 为 sqlite Row 列表。"""
    spec = SALARY_EXPORT_TYPES[export_type]
    wb = Workbook()
    ws = wb.active
    ws.title = spec["title"]
    ws.append([h for h, _ in spec["columns"]])
    _style_header(ws)
    for r in results:
        ws.append([r[f] for _, f in spec["columns"]])
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf, spec["title"]


ATTENDANCE_EXPORT_COLUMNS = [
    ("月份", "month"), ("员工姓名", "employee_name"), ("应出勤天数", "due_days"),
    ("实际出勤天数", "actual_days"), ("迟到次数", "late_count"), ("早退次数", "early_count"),
    ("请假天数", "leave_days"), ("缺勤天数", "absent_days"), ("是否满勤", "is_full"),
    ("考勤扣款", "deduction"), ("备注", "note"),
]


def export_attendance(rows):
    wb = Workbook()
    ws = wb.active
    ws.title = "考勤汇总"
    ws.append([h for h, _ in ATTENDANCE_EXPORT_COLUMNS])
    _style_header(ws)
    for r in rows:
        vals = []
        for _, f in ATTENDANCE_EXPORT_COLUMNS:
            v = r[f]
            if f == "is_full":
                v = "是" if v else "否"
            vals.append(v)
        ws.append(vals)
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf
