from flask import jsonify
from flask_login import LoginManager, UserMixin
from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import check_password_hash, generate_password_hash

db = SQLAlchemy()
login_manager = LoginManager()


class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    password_hash = db.Column(db.String(256), nullable=False)
    saved_replays = db.relationship("SavedReplay", backref="user", lazy=True)

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)


class FantasyTeam(db.Model):
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), primary_key=True)
    drivers = db.Column(db.JSON, nullable=False)
    budget_mode = db.Column(db.Boolean, nullable=False)


class SavedReplay(db.Model):
    __table_args__ = (
        db.Index("ix_replays_owner_created", "user_id", "created_at"),
        db.CheckConstraint("year BETWEEN 1950 AND 2100", name="ck_replay_year"),
    )
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    year = db.Column(db.Integer, nullable=False)
    event_name = db.Column(db.String(120), nullable=False)
    label = db.Column(db.String(200), default="")
    created_at = db.Column(db.DateTime, server_default=db.func.now())


@login_manager.user_loader
def load_user(user_id):
    try:
        return db.session.get(User, int(user_id))
    except (TypeError, ValueError):
        return None


@login_manager.unauthorized_handler
def unauthorized():
    # The API is consumed by the Next.js frontend, so answer with JSON rather
    # than redirecting to an HTML login page (which no longer exists).
    return jsonify({"error": "Please sign in to use this feature."}), 401
