"""业务页面：员工管理、规则配置、数据导入、工资计算/查询/导出。"""
import json
from datetime import date

from flask import (Blueprint, abort, flash, g, redirect, render_template,
                   request, send_file, url_for)

from .auth import login_required, roles_required
from .calc import POSITION_CALCS, calc_employee
from .db import get_db
from .excel_io import (IMPORT_SPECS, build_template, export_attendance,
                       export_salary, parse_import, save_import)
from .rules import DEFAULT_RULES, get_rules, save_rules

bp = Blueprint("views", __name__)

POSITIONS = ["教管", "GPA管家", "主管"]
GRADES = ["普通", "高级", "资深", "主管"]
STATUSES = ["待复核", "已核算", "已发放"]


def current_month():
    return date.today().strftime("%Y-%m")


def dept_filter():
    """部门主管只能看本部门数据，返回 (SQL片段, 参数列表)。"""
    if g.user["role"] == "supervisor" and g.user["department"]:
        return " AND department = ?", [g.user["department"]]
    return "", []


# ---------- 首页 ----------

@bp.route("/")
@login_required
def dashboard():
    db = get_db()
    month = request.args.get("month") or current_month()
    where, params = dept_filter()
    stats = {
        "employees": db.execute(
            f"SELECT COUNT(*) FROM employees WHERE active = 1{where}", params).fetchone()[0],
        "results": db.execute(
            f"SELECT COUNT(*) FROM salary_results WHERE month = ?{where}",
            [month] + params).fetchone()[0],
        "flagged": db.execute(
            f"SELECT COUNT(*) FROM salary_results WHERE month = ? AND flags != ''{where}",
            [month] + params).fetchone()[0],
        "total_gross": db.execute(
            f"SELECT COALESCE(SUM(gross),0) FROM salary_results WHERE month = ?{where}",
            [month] + params).fetchone()[0],
    }
    return render_template("dashboard.html", stats=stats, month=month)


# ---------- 员工管理 ----------

@bp.route("/employees")
@roles_required("admin", "supervisor")
def employees():
    where, params = dept_filter()
    rows = get_db().execute(
        f"SELECT * FROM employees WHERE 1=1{where} ORDER BY department, position, name",
        params).fetchall()
    return render_template("employees.html", employees=rows)


@bp.route("/employees/new", methods=("GET", "POST"))
@bp.route("/employees/<int:emp_id>/edit", methods=("GET", "POST"))
@roles_required("admin")
def employee_form(emp_id=None):
    db = get_db()
    emp = None
    if emp_id is not None:
        emp = db.execute("SELECT * FROM employees WHERE id = ?", (emp_id,)).fetchone()
        if emp is None:
            abort(404)
    rules = get_rules()
    if request.method == "POST":
        f = request.form
        name = f.get("name", "").strip()
        position = f.get("position", "")
        if not name or position not in POSITIONS:
            flash("员工姓名、岗位为必填项")
        else:
            values = (
                name, f.get("emp_no", "").strip(), f.get("department", "").strip(),
                position, f.get("grade", "普通"),
                float(f.get("base_salary") or 0), float(f.get("full_attendance_bonus") or 0),
                f.get("hire_date", ""), 1 if f.get("active") == "1" else 0,
                f.get("note", "").strip(),
            )
            if emp is None:
                db.execute(
                    "INSERT INTO employees (name, emp_no, department, position, grade,"
                    " base_salary, full_attendance_bonus, hire_date, active, note)"
                    " VALUES (?,?,?,?,?,?,?,?,?,?)", values)
            else:
                db.execute(
                    "UPDATE employees SET name=?, emp_no=?, department=?, position=?, grade=?,"
                    " base_salary=?, full_attendance_bonus=?, hire_date=?, active=?, note=?"
                    " WHERE id=?", values + (emp_id,))
            db.commit()
            flash("员工信息已保存")
            return redirect(url_for("views.employees"))
    return render_template("employee_form.html", emp=emp, positions=POSITIONS,
                           grades=GRADES, base_salary_map=rules["base_salary"],
                           default_full_bonus=rules["full_attendance_bonus"])


# ---------- 规则配置 ----------

@bp.route("/rules", methods=("GET", "POST"))
@roles_required("admin")
def rules_config():
    if request.method == "POST":
        try:
            rules = json.loads(request.form.get("rules_json", ""))
        except json.JSONDecodeError as exc:
            flash(f"JSON 格式错误：{exc}")
        else:
            save_rules(rules)
            flash("规则已保存，重新执行工资计算后生效")
            return redirect(url_for("views.rules_config"))
    rules_json = json.dumps(get_rules(), ensure_ascii=False, indent=2)
    default_json = json.dumps(DEFAULT_RULES, ensure_ascii=False, indent=2)
    return render_template("rules.html", rules_json=rules_json, default_json=default_json)


# ---------- Excel 导入 ----------

@bp.route("/import/<kind>", methods=("GET", "POST"))
@login_required
def import_data(kind):
    spec = IMPORT_SPECS.get(kind)
    if spec is None:
        abort(404)
    if g.user["role"] not in spec["roles"] and g.user["role"] != "admin":
        flash("当前角色无权导入该类数据")
        return redirect(url_for("views.dashboard"))
    result = None
    if request.method == "POST":
        file = request.files.get("file")
        if not file or not file.filename:
            flash("请选择要上传的 Excel 文件")
        elif not file.filename.lower().endswith((".xlsx", ".xlsm")):
            flash("仅支持 .xlsx 格式文件")
        else:
            try:
                rows, errors = parse_import(kind, file.stream)
            except Exception as exc:
                rows, errors = [], [f"文件解析失败：{exc}"]
            saved = save_import(get_db(), kind, rows) if rows else 0
            result = {"saved": saved, "errors": errors}
    return render_template("import.html", kind=kind, spec=spec, result=result)


@bp.route("/import/<kind>/template")
@login_required
def import_template(kind):
    if kind not in IMPORT_SPECS:
        abort(404)
    buf = build_template(kind)
    return send_file(buf, as_attachment=True,
                     download_name=f"{IMPORT_SPECS[kind]['title']}导入模板.xlsx",
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


# ---------- 考勤查询（人事） ----------

@bp.route("/attendance")
@roles_required("admin", "hr")
def attendance_list():
    month = request.args.get("month") or current_month()
    rows = get_db().execute(
        "SELECT * FROM attendance WHERE month = ? ORDER BY employee_name", (month,)).fetchall()
    return render_template("attendance.html", rows=rows, month=month)


@bp.route("/attendance/export")
@roles_required("admin", "hr")
def attendance_export():
    month = request.args.get("month") or current_month()
    rows = get_db().execute(
        "SELECT * FROM attendance WHERE month = ? ORDER BY employee_name", (month,)).fetchall()
    buf = export_attendance(rows)
    return send_file(buf, as_attachment=True, download_name=f"考勤汇总_{month}.xlsx",
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


# ---------- 工资计算与查询 ----------

@bp.route("/salary")
@login_required
def salary_list():
    db = get_db()
    month = request.args.get("month") or current_month()
    where, params = dept_filter()
    rows = db.execute(
        f"SELECT * FROM salary_results WHERE month = ?{where} "
        "ORDER BY department, position, employee_name", [month] + params).fetchall()
    total = sum(r["gross"] for r in rows)
    return render_template("salary_list.html", rows=rows, month=month, total=total,
                           statuses=STATUSES)


@bp.route("/salary/calculate", methods=("POST",))
@roles_required("admin", "supervisor")
def salary_calculate():
    month = request.form.get("month") or current_month()
    db = get_db()
    rules = get_rules()
    where, params = dept_filter()
    emps = db.execute(
        f"SELECT * FROM employees WHERE active = 1{where} ORDER BY id", params).fetchall()
    count = 0
    for emp in emps:
        perf = None
        if emp["position"] in POSITION_CALCS:
            table = POSITION_CALCS[emp["position"]][0]
            perf = db.execute(
                f"SELECT * FROM {table} WHERE month = ? AND employee_name = ?",
                (month, emp["name"])).fetchone()
        att = db.execute(
            "SELECT * FROM attendance WHERE month = ? AND employee_name = ?",
            (month, emp["name"])).fetchone()
        res = calc_employee(emp, perf, att, rules)
        db.execute(
            "INSERT INTO salary_results (month, employee_id, employee_name, department,"
            " position, grade, base_salary, full_bonus, post_perf, mgmt_perf, reward,"
            " deduction, gross, detail_json, flags, status, calculated_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'待复核', datetime('now','localtime'))"
            " ON CONFLICT(month, employee_id) DO UPDATE SET"
            " employee_name=excluded.employee_name, department=excluded.department,"
            " position=excluded.position, grade=excluded.grade,"
            " base_salary=excluded.base_salary, full_bonus=excluded.full_bonus,"
            " post_perf=excluded.post_perf, mgmt_perf=excluded.mgmt_perf,"
            " reward=excluded.reward, deduction=excluded.deduction, gross=excluded.gross,"
            " detail_json=excluded.detail_json, flags=excluded.flags,"
            " status='待复核', calculated_at=excluded.calculated_at",
            (month, emp["id"], emp["name"], emp["department"], emp["position"], emp["grade"],
             res["base_salary"], res["full_bonus"], res["post_perf"], res["mgmt_perf"],
             res["reward"], res["deduction"], res["gross"],
             json.dumps(res["lines"], ensure_ascii=False), "；".join(res["flags"])))
        count += 1
    db.commit()
    flash(f"{month} 工资计算完成，共 {count} 名员工" if count else "没有可计算的在职员工")
    return redirect(url_for("views.salary_list", month=month))


@bp.route("/salary/<int:result_id>")
@login_required
def salary_detail(result_id):
    db = get_db()
    row = db.execute("SELECT * FROM salary_results WHERE id = ?", (result_id,)).fetchone()
    if row is None:
        abort(404)
    if g.user["role"] == "supervisor" and g.user["department"] \
            and row["department"] != g.user["department"]:
        abort(403)
    lines = json.loads(row["detail_json"])
    return render_template("salary_detail.html", row=row, lines=lines)


@bp.route("/salary/export")
@login_required
def salary_export():
    db = get_db()
    month = request.args.get("month") or current_month()
    where, params = dept_filter()
    rows = db.execute(
        f"SELECT * FROM salary_results WHERE month = ?{where} "
        "ORDER BY department, position, employee_name", [month] + params).fetchall()
    buf = export_salary(rows, title=f"{month}工资表")
    return send_file(buf, as_attachment=True, download_name=f"工资表_{month}.xlsx",
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@bp.route("/salary/mark", methods=("POST",))
@roles_required("admin", "finance")
def salary_mark():
    """财务标记工资状态：已核算/已发放。"""
    month = request.form.get("month") or current_month()
    status = request.form.get("status")
    ids = request.form.getlist("result_id")
    if status not in STATUSES:
        flash("无效的状态")
    elif not ids:
        flash("请先勾选要标记的记录")
    else:
        db = get_db()
        db.executemany("UPDATE salary_results SET status = ? WHERE id = ?",
                       [(status, i) for i in ids])
        db.commit()
        flash(f"已将 {len(ids)} 条记录标记为「{status}」")
    return redirect(url_for("views.salary_list", month=month))
