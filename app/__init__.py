import os

from flask import Flask


def create_app(test_config=None):
    app = Flask(__name__)
    app.config.from_mapping(
        SECRET_KEY=os.environ.get("SECRET_KEY", "dev-salary-system-change-me"),
        DATABASE=os.environ.get(
            "DATABASE", os.path.join(app.root_path, "..", "instance", "salary.db")),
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
