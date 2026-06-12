"""业务页面：员工管理、规则配置、数据导入、工资计算/复核/查询/导出。"""
import json
import os
import uuid
from datetime import date

from flask import (Blueprint, abort, current_app, flash, g, redirect,
                   render_template, request, send_file, url_for)

from .auth import login_required, roles_required
from .calc import POSITION_CALCS, calc_employee
from .db import get_db
from .excel_io import (IMPORT_SPECS, SALARY_EXPORT_TYPES, build_template,
                       export_attendance, export_salary, find_duplicates,
                       parse_import, save_import)
from .rules import DEFAULT_RULES, get_rules, save_rules

bp = Blueprint("views", __name__)

POSITIONS = ["教管", "GPA管家", "主管"]
GRADES = ["普通", "高级", "资深", "主管"]
STATUSES = ["待复核", "已复核", "已核算", "已发放"]
# 各角色可标记的状态（文档 14：结果确认后普通用户不能修改，只能管理员解锁）
MARKABLE = {
    "admin": STATUSES,
    "supervisor": ["已复核"],
    "finance": ["已核算", "已发放"],
}

XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def current_month():
    return date.today().strftime("%Y-%m")


def dept_filter():
    """部门主管只能看本部门数据，返回 (SQL片段, 参数列表)。"""
    if g.user["role"] == "supervisor" and g.user["department"]:
        return " AND department = ?", [g.user["department"]]
    return "", []


# ---------- 首页仪表盘（文档 7.2） ----------

@bp.route("/")
@login_required
def dashboard():
    db = get_db()
    month = request.args.get("month") or current_month()
    where, params = dept_filter()
    active_emps = db.execute(
        f"SELECT name FROM employees WHERE active = 1{where}", params).fetchall()
    active_names = {r["name"] for r in active_emps}
    imported = set()
    for table in ("perf_jiaoguan", "perf_gpa", "perf_supervisor"):
        for r in db.execute(f"SELECT employee_name FROM {table} WHERE month = ?", (month,)):
            imported.add(r["employee_name"])
    imported &= active_names
    sums = db.execute(
        f"SELECT COALESCE(SUM(gross),0) AS total,"
        f" COALESCE(SUM(post_perf + mgmt_perf + reward),0) AS perf"
        f" FROM salary_results WHERE month = ?{where}", [month] + params).fetchone()
    stats = {
        "imported": len(imported),
        "not_imported": len(active_names) - len(imported),
        "total_gross": sums["total"],
        "total_perf": sums["perf"],
        "flagged": db.execute(
            f"SELECT COUNT(*) FROM salary_results WHERE month = ? AND flags != ''{where}",
            [month] + params).fetchone()[0],
        "pending": db.execute(
            f"SELECT COUNT(*) FROM salary_results WHERE month = ? AND status = '待复核'{where}",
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


# ---------- 规则配置（文档 7.6） ----------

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


# ---------- Excel 导入：上传 → 预览 → 确认（文档 7.4 / 10 / 14） ----------

def _pending_dir():
    path = os.path.join(current_app.config["DATABASE"] and
                        os.path.dirname(current_app.config["DATABASE"]) or ".", "pending_imports")
    os.makedirs(path, exist_ok=True)
    return path


def _import_warnings(kind, rows):
    """导入前校验警告：未匹配到员工、负数金额（文档第 10 章）。"""
    db = get_db()
    known = {r["name"] for r in db.execute("SELECT name FROM employees").fetchall()}
    warnings = []
    unknown = sorted({r["employee_name"] for r in rows if r["employee_name"] not in known})
    if unknown:
        warnings.append(f"以下员工未在员工信息中登记，导入后不会参与工资计算：{'、'.join(unknown)}")
    numeric_fields = [(h, f) for h, f, t, _ in IMPORT_SPECS[kind]["columns"] if t in ("num", "pct")]
    for i, r in enumerate(rows, start=1):
        negatives = [h for h, f in numeric_fields
                     if isinstance(r.get(f), (int, float)) and r[f] < 0]
        if negatives:
            warnings.append(f"预览第{i}行存在负数金额（{'、'.join(negatives)}），请确认无误后再导入")
    return warnings


def _check_import_role(spec):
    if g.user["role"] not in spec["roles"] and g.user["role"] != "admin":
        flash("当前角色无权导入该类数据")
        return False
    return True


@bp.route("/import/<kind>", methods=("GET", "POST"))
@login_required
def import_data(kind):
    spec = IMPORT_SPECS.get(kind)
    if spec is None:
        abort(404)
    if not _check_import_role(spec):
        return redirect(url_for("views.dashboard"))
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
            if not rows and errors:
                return render_template("import.html", kind=kind, spec=spec,
                                       errors=errors, preview=None)
            token = uuid.uuid4().hex
            with open(os.path.join(_pending_dir(), f"{token}.json"), "w",
                      encoding="utf-8") as fh:
                json.dump({"kind": kind, "rows": rows}, fh, ensure_ascii=False)
            dups = find_duplicates(get_db(), kind, rows)
            preview = {
                "token": token,
                "rows": rows[:20],
                "total": len(rows),
                "errors": errors,
                "warnings": _import_warnings(kind, rows),
                "duplicates": len(dups),
                "headers": [h for h, _, _, _ in spec["columns"]],
                "fields": [f for _, f, _, _ in spec["columns"]],
            }
            return render_template("import.html", kind=kind, spec=spec,
                                   preview=preview, errors=None)
    return render_template("import.html", kind=kind, spec=spec, preview=None, errors=None)


@bp.route("/import/<kind>/confirm", methods=("POST",))
@login_required
def import_confirm(kind):
    spec = IMPORT_SPECS.get(kind)
    if spec is None:
        abort(404)
    if not _check_import_role(spec):
        return redirect(url_for("views.dashboard"))
    token = request.form.get("token", "")
    path = os.path.join(_pending_dir(), f"{token}.json")
    if not token or not token.isalnum() or not os.path.exists(path):
        flash("导入会话已失效，请重新上传文件")
        return redirect(url_for("views.import_data", kind=kind))
    with open(path, encoding="utf-8") as fh:
        pending = json.load(fh)
    os.unlink(path)
    if pending.get("kind") != kind:
        flash("导入数据与入口不匹配，请重新上传")
        return redirect(url_for("views.import_data", kind=kind))
    if request.form.get("action") == "cancel":
        flash("已取消导入")
        return redirect(url_for("views.import_data", kind=kind))
    overwrite = request.form.get("mode", "overwrite") == "overwrite"
    saved, skipped = save_import(get_db(), kind, pending["rows"], overwrite=overwrite)
    msg = f"成功导入 {saved} 行"
    if skipped:
        msg += f"，跳过已存在记录 {skipped} 行"
    flash(msg)
    return redirect(url_for("views.import_data", kind=kind))


@bp.route("/import/<kind>/template")
@login_required
def import_template(kind):
    if kind not in IMPORT_SPECS:
        abort(404)
    buf = build_template(kind)
    return send_file(buf, as_attachment=True,
                     download_name=f"{IMPORT_SPECS[kind]['title']}导入模板.xlsx",
                     mimetype=XLSX_MIME)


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
                     mimetype=XLSX_MIME)


# ---------- 工资计算与查询（文档 7.5） ----------

def _salary_query_filters():
    month = request.args.get("month") or request.form.get("month") or current_month()
    position = request.args.get("position") or request.form.get("position") or ""
    where, params = dept_filter()
    if position in POSITIONS:
        where += " AND position = ?"
        params = params + [position]
    return month, position, where, params


@bp.route("/salary")
@login_required
def salary_list():
    db = get_db()
    month, position, where, params = _salary_query_filters()
    rows = db.execute(
        f"SELECT * FROM salary_results WHERE month = ?{where} "
        "ORDER BY department, position, employee_name", [month] + params).fetchall()
    total = sum(r["gross"] for r in rows)
    markable = MARKABLE.get(g.user["role"], [])
    return render_template("salary_list.html", rows=rows, month=month, total=total,
                           position=position, positions=POSITIONS, markable=markable)


def _recalc_one(db, emp, month, rules, adjustment=0.0, adjustment_reason=""):
    perf = None
    if emp["position"] in POSITION_CALCS:
        table = POSITION_CALCS[emp["position"]][0]
        perf = db.execute(
            f"SELECT * FROM {table} WHERE month = ? AND employee_name = ?",
            (month, emp["name"])).fetchone()
    att = db.execute(
        "SELECT * FROM attendance WHERE month = ? AND employee_name = ?",
        (month, emp["name"])).fetchone()
    res = calc_employee(emp, perf, att, rules, adjustment, adjustment_reason)
    db.execute(
        "INSERT INTO salary_results (month, employee_id, employee_name, department,"
        " position, grade, base_salary, full_bonus, post_perf, mgmt_perf, reward,"
        " deduction, gross, adjustment, adjustment_reason, detail_json, flags,"
        " status, calculated_at)"
        " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'待复核', datetime('now','localtime'))"
        " ON CONFLICT(month, employee_id) DO UPDATE SET"
        " employee_name=excluded.employee_name, department=excluded.department,"
        " position=excluded.position, grade=excluded.grade,"
        " base_salary=excluded.base_salary, full_bonus=excluded.full_bonus,"
        " post_perf=excluded.post_perf, mgmt_perf=excluded.mgmt_perf,"
        " reward=excluded.reward, deduction=excluded.deduction, gross=excluded.gross,"
        " adjustment=excluded.adjustment, adjustment_reason=excluded.adjustment_reason,"
        " detail_json=excluded.detail_json, flags=excluded.flags,"
        " status='待复核', calculated_at=excluded.calculated_at",
        (month, emp["id"], emp["name"], emp["department"], emp["position"], emp["grade"],
         res["base_salary"], res["full_bonus"], res["post_perf"], res["mgmt_perf"],
         res["reward"], res["deduction"], res["gross"], adjustment, adjustment_reason,
         json.dumps(res["lines"], ensure_ascii=False), "；".join(res["flags"])))


@bp.route("/salary/calculate", methods=("POST",))
@roles_required("admin", "supervisor")
def salary_calculate():
    month, position, where, params = _salary_query_filters()
    db = get_db()
    rules = get_rules()
    emps = db.execute(
        f"SELECT * FROM employees WHERE active = 1{where} ORDER BY id", params).fetchall()
    count = skipped = 0
    for emp in emps:
        existing = db.execute(
            "SELECT status, adjustment, adjustment_reason FROM salary_results"
            " WHERE month = ? AND employee_id = ?", (month, emp["id"])).fetchone()
        if existing and existing["status"] != "待复核":
            skipped += 1  # 已确认的结果锁定，需管理员先解锁
            continue
        adj = existing["adjustment"] if existing else 0.0
        adj_reason = existing["adjustment_reason"] if existing else ""
        _recalc_one(db, emp, month, rules, adj, adj_reason)
        count += 1
    db.commit()
    msg = f"{month} 工资计算完成，共 {count} 名员工" if count else "没有可计算的在职员工"
    if skipped:
        msg += f"；{skipped} 条已确认记录被锁定跳过（管理员可在明细页解锁）"
    flash(msg)
    return redirect(url_for("views.salary_list", month=month, position=position))


def _get_result_or_403(result_id):
    db = get_db()
    row = db.execute("SELECT * FROM salary_results WHERE id = ?", (result_id,)).fetchone()
    if row is None:
        abort(404)
    if g.user["role"] == "supervisor" and g.user["department"] \
            and row["department"] != g.user["department"]:
        abort(403)
    return row


@bp.route("/salary/<int:result_id>")
@login_required
def salary_detail(result_id):
    row = _get_result_or_403(result_id)
    lines = json.loads(row["detail_json"])
    locked = row["status"] != "待复核"
    can_edit = g.user["role"] == "admin" or (
        g.user["role"] == "supervisor" and not locked)
    markable = MARKABLE.get(g.user["role"], [])
    return render_template("salary_detail.html", row=row, lines=lines, locked=locked,
                           can_edit=can_edit, markable=markable)


@bp.route("/salary/<int:result_id>/recalculate", methods=("POST",))
@roles_required("admin", "supervisor")
def salary_recalculate(result_id):
    """单人重新计算（文档 7.5），保留人工调整金额。"""
    row = _get_result_or_403(result_id)
    if row["status"] != "待复核" and g.user["role"] != "admin":
        flash("该记录已确认锁定，请联系管理员解锁后再计算")
        return redirect(url_for("views.salary_detail", result_id=result_id))
    db = get_db()
    emp = db.execute("SELECT * FROM employees WHERE id = ?", (row["employee_id"],)).fetchone()
    if emp is None:
        flash("员工信息不存在，无法重新计算")
        return redirect(url_for("views.salary_detail", result_id=result_id))
    _recalc_one(db, emp, row["month"], get_rules(), row["adjustment"], row["adjustment_reason"])
    db.commit()
    flash("已重新计算")
    return redirect(url_for("views.salary_detail", result_id=result_id))


@bp.route("/salary/<int:result_id>/adjust", methods=("POST",))
@roles_required("admin", "supervisor")
def salary_adjust(result_id):
    """复核时手动调整金额并填写原因（文档 7.7）。"""
    row = _get_result_or_403(result_id)
    if row["status"] != "待复核" and g.user["role"] != "admin":
        flash("该记录已确认锁定，请联系管理员解锁后再调整")
        return redirect(url_for("views.salary_detail", result_id=result_id))
    try:
        adjustment = float(request.form.get("adjustment") or 0)
    except ValueError:
        flash("调整金额必须是数字")
        return redirect(url_for("views.salary_detail", result_id=result_id))
    reason = request.form.get("adjustment_reason", "").strip()
    if adjustment and not reason:
        flash("调整金额时必须填写调整原因")
        return redirect(url_for("views.salary_detail", result_id=result_id))
    db = get_db()
    emp = db.execute("SELECT * FROM employees WHERE id = ?", (row["employee_id"],)).fetchone()
    if emp is None:
        flash("员工信息不存在，无法调整")
        return redirect(url_for("views.salary_detail", result_id=result_id))
    _recalc_one(db, emp, row["month"], get_rules(), adjustment, reason)
    db.commit()
    flash("调整已保存并重新计算")
    return redirect(url_for("views.salary_detail", result_id=result_id))


@bp.route("/salary/export")
@login_required
def salary_export():
    db = get_db()
    month, position, where, params = _salary_query_filters()
    export_type = request.args.get("type", "detail")
    if export_type not in SALARY_EXPORT_TYPES:
        abort(404)
    if export_type == "abnormal":
        where += " AND flags != ''"
    rows = db.execute(
        f"SELECT * FROM salary_results WHERE month = ?{where} "
        "ORDER BY department, position, employee_name", [month] + params).fetchall()
    buf, title = export_salary(rows, export_type)
    return send_file(buf, as_attachment=True, download_name=f"{title}_{month}.xlsx",
                     mimetype=XLSX_MIME)


@bp.route("/salary/mark", methods=("POST",))
@roles_required("admin", "supervisor", "finance")
def salary_mark():
    """标记工资状态：主管标已复核，财务标已核算/已发放，管理员可解锁回待复核。"""
    month = request.form.get("month") or current_month()
    status = request.form.get("status")
    ids = request.form.getlist("result_id")
    allowed = MARKABLE.get(g.user["role"], [])
    if status not in allowed:
        flash("当前角色无权标记该状态")
    elif not ids:
        flash("请先勾选要标记的记录")
    else:
        db = get_db()
        db.executemany("UPDATE salary_results SET status = ? WHERE id = ?",
                       [(status, i) for i in ids])
        db.commit()
        flash(f"已将 {len(ids)} 条记录标记为「{status}」")
    return redirect(url_for("views.salary_list", month=month))
