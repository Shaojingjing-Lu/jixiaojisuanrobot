import os

from flask import Flask


def _default_db_path(root_path):
    # Vercel 等 Serverless 平台文件系统只读，仅 /tmp 可写；
    # 注意该目录不持久，跨实例/重新部署后数据会丢失，正式使用请配置 DATABASE 指向持久存储
    if os.environ.get("VERCEL"):
        return "/tmp/salary.db"
    return os.path.join(root_path, "..", "instance", "salary.db")


def create_app(test_config=None):
    app = Flask(__name__)
    app.config.from_mapping(
        SECRET_KEY=os.environ.get("SECRET_KEY", "dev-salary-system-change-me"),
        DATABASE=os.environ.get("DATABASE", _default_db_path(app.root_path)),
        MAX_CONTENT_LENGTH=10 * 1024 * 1024,
    )
    if test_config:
        app.config.update(test_config)

    from . import auth, db, views
    db.init_app(app)
    app.register_blueprint(auth.bp)
    app.register_blueprint(views.bp)

    from .auth import ROLES
    app.jinja_env.globals["ROLE_NAMES"] = ROLES
    return app
