import os
from flask import Flask, redirect, url_for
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
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("COOKIE_SECURE", "0") == "1",
        MAX_CONTENT_LENGTH=2 * 1024 * 1024,
    )
    db.init_app(app)
    login_manager.init_app(app)
    migrate.init_app(app, db)
    csrf.init_app(app)
    app.register_blueprint(bp)

    @login_manager.user_loader
    def load_user(user_id):
        return db.session.get(User, int(user_id))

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
            raise SystemExit("Set a strong BOOTSTRAP_ADMIN_PASSWORD in .env first.")
        if User.query.filter_by(username=username).first():
            print("Admin already exists.")
            return
        user = User(username=username, full_name="System Administrator", role="admin",
                    password_hash=generate_password_hash(password))
        db.session.add(user)
        db.session.commit()
        print(f"Created admin account: {username}")

    return app
