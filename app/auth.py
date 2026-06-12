"""登录、会话与账号管理。"""
import functools

from flask import (Blueprint, flash, g, redirect, render_template, request,
                   session, url_for)
from werkzeug.security import check_password_hash, generate_password_hash

from .db import get_db

bp = Blueprint("auth", __name__)

ROLES = {
    "admin": "管理员",
    "supervisor": "部门主管",
    "hr": "人事",
    "finance": "财务",
}


@bp.before_app_request
def load_user():
    user_id = session.get("user_id")
    g.user = None
    if user_id is not None:
        g.user = get_db().execute(
            "SELECT * FROM users WHERE id = ? AND status = '启用'", (user_id,)
        ).fetchone()
        if g.user is None:
            session.clear()


def login_required(view):
    @functools.wraps(view)
    def wrapped(**kwargs):
        if g.user is None:
            return redirect(url_for("auth.login"))
        return view(**kwargs)
    return wrapped


def roles_required(*roles):
    def decorator(view):
        @functools.wraps(view)
        def wrapped(**kwargs):
            if g.user is None:
                return redirect(url_for("auth.login"))
            if g.user["role"] not in roles:
                flash("当前角色无权访问该功能")
                return redirect(url_for("views.dashboard"))
            return view(**kwargs)
        return wrapped
    return decorator


@bp.route("/login", methods=("GET", "POST"))
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = get_db().execute(
            "SELECT * FROM users WHERE username = ?", (username,)
        ).fetchone()
        if user is None or not check_password_hash(user["password_hash"], password):
            flash("用户名或密码错误")
        elif user["status"] != "启用":
            flash("账号已停用，请联系管理员")
        else:
            session.clear()
            session["user_id"] = user["id"]
            return redirect(url_for("views.dashboard"))
    return render_template("login.html")


@bp.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("auth.login"))


@bp.route("/users")
@roles_required("admin")
def users():
    rows = get_db().execute("SELECT * FROM users ORDER BY id").fetchall()
    return render_template("users.html", users=rows, roles=ROLES)


@bp.route("/users/create", methods=("POST",))
@roles_required("admin")
def create_user():
    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")
    role = request.form.get("role", "")
    department = request.form.get("department", "").strip()
    if not username or not password or role not in ROLES:
        flash("用户名、密码、角色均为必填")
        return redirect(url_for("auth.users"))
    db = get_db()
    if db.execute("SELECT id FROM users WHERE username = ?", (username,)).fetchone():
        flash(f"用户名「{username}」已存在")
        return redirect(url_for("auth.users"))
    db.execute(
        "INSERT INTO users (username, password_hash, role, department) VALUES (?,?,?,?)",
        (username, generate_password_hash(password), role, department),
    )
    db.commit()
    flash(f"账号「{username}」创建成功")
    return redirect(url_for("auth.users"))


@bp.route("/users/<int:user_id>/toggle", methods=("POST",))
@roles_required("admin")
def toggle_user(user_id):
    db = get_db()
    user = db.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    if user is None:
        flash("账号不存在")
    elif user["id"] == g.user["id"]:
        flash("不能停用自己的账号")
    else:
        new_status = "停用" if user["status"] == "启用" else "启用"
        db.execute("UPDATE users SET status = ? WHERE id = ?", (new_status, user_id))
        db.commit()
        flash(f"账号「{user['username']}」已{new_status}")
    return redirect(url_for("auth.users"))


@bp.route("/users/<int:user_id>/reset", methods=("POST",))
@roles_required("admin")
def reset_password(user_id):
    password = request.form.get("password", "")
    if not password:
        flash("新密码不能为空")
        return redirect(url_for("auth.users"))
    db = get_db()
    db.execute("UPDATE users SET password_hash = ? WHERE id = ?",
               (generate_password_hash(password), user_id))
    db.commit()
    flash("密码已重置")
    return redirect(url_for("auth.users"))
