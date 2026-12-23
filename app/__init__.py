import os
import time
import logging

from flask import Flask, redirect, url_for, request, g
from werkzeug.exceptions import HTTPException, InternalServerError
from flask_login import LoginManager
from flask_migrate import Migrate
from flask_wtf.csrf import CSRFProtect

from .extensions import db
from .models import User
from .routes import bp

login_manager = LoginManager()
login_manager.login_view = "auth.login"
migrate = Migrate()
csrf = CSRFProtect()


def create_app():
    app = Flask(__name__)

    app.config.update(
        SECRET_KEY=os.environ.get("FLASK_SECRET_KEY", "unsafe-dev-key-change-me"),
        SQLALCHEMY_DATABASE_URI=os.environ.get("DATABASE_URL", "sqlite:///dev.db"),
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
        SESSION_COOKIE_NAME="msr_session",
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("COOKIE_SECURE", "0") == "1",
        MAX_CONTENT_LENGTH=2 * 1024 * 1024,
    )

    # APPLICATION LOGGING
    log_level = os.environ.get("LOG_LEVEL", "INFO").upper()
    app.logger.setLevel(getattr(logging, log_level, logging.INFO))

    formatter = logging.Formatter(
        "%(asctime)s | %(levelname)s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S"
    )

    for handler in app.logger.handlers:
        handler.setFormatter(formatter)
        handler.setLevel(getattr(logging, log_level, logging.INFO))

    app.logger.info("MSR Diesel Management application initializing")

    db.init_app(app)
    login_manager.init_app(app)
    migrate.init_app(app, db)
    csrf.init_app(app)

    app.register_blueprint(bp)

    @login_manager.user_loader
    def load_user(user_id):
        return db.session.get(User, int(user_id))

    # REQUEST START TIME
    @app.before_request
    def log_request_start():
        g.request_started_at = time.perf_counter()

    # HTTP REQUEST / RESPONSE LOGGING
    @app.after_request
    def log_request_end(response):
        started = getattr(g, "request_started_at", None)

        if started is not None:
            duration_ms = round((time.perf_counter() - started) * 1000, 2)

            if not request.path.startswith("/static/"):
                app.logger.info(
                    "HTTP %s %s | Status: %s | Duration: %s ms",
                    request.method,
                    request.path,
                    response.status_code,
                    duration_ms
                )

        return response

    # HTTP ERROR LOGGING
    @app.errorhandler(HTTPException)
    def handle_http_error(error):
        status = error.code or 500

        app.logger.warning(
            "HTTP ERROR | Method: %s | Path: %s | Status: %s | Error: %s",
            request.method,
            request.path,
            status,
            error.name
        )

        return error.get_response()

    # UNEXPECTED PYTHON EXCEPTION LOGGING
    @app.errorhandler(Exception)
    def handle_unexpected_error(error):
        app.logger.exception(
            "UNHANDLED APPLICATION EXCEPTION | Method: %s | Path: %s",
            request.method,
            request.path
        )

        return InternalServerError().get_response()

    @app.get("/")
    def index():
        return redirect(url_for("auth.login"))

    @app.cli.command("create-admin")
    def create_admin():
        from .models import User
        from werkzeug.security import generate_password_hash

        username = os.environ.get("BOOTSTRAP_ADMIN_USERNAME", "admin")
        password = os.environ.get("BOOTSTRAP_ADMIN_PASSWORD", "")

        if not password or password == "CHANGE_THIS_BEFORE_FIRST_START":
            raise SystemExit(
                "Set a strong BOOTSTRAP_ADMIN_PASSWORD in .env first."
            )

        if User.query.filter_by(username=username).first():
            print("Admin already exists.")
            return

        user = User(
            username=username,
            full_name="System Administrator",
            role="admin",
            password_hash=generate_password_hash(password)
        )

        db.session.add(user)
        db.session.commit()

        print(f"Created admin account: {username}")

    app.logger.info("MSR Diesel Management application initialized successfully")

    return app
