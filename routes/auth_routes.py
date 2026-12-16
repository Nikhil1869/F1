"""
Optional accounts.

All race analytics and the learning features are public. An account is only
needed for user-specific persistence (saved replays). The legacy HTML
``/login`` ``/register`` ``/logout`` routes were removed: they rendered
templates deleted in the Next.js migration and always returned HTTP 500.
"""

import logging
import re

from sqlalchemy.exc import IntegrityError

from flask import Blueprint, current_app, jsonify, request, session
from flask_login import current_user, login_required, login_user, logout_user
from werkzeug.security import check_password_hash, generate_password_hash

from extensions import auth_limit, limiter
from models import SavedReplay, User, db
from services.validation import ValidationError

auth_bp = Blueprint("auth", __name__)
log = logging.getLogger(__name__)

ACCOUNTS_OFF_MESSAGE = ("Accounts are turned off on this public demo because it has no durable database. "
                        "Every analysis works without signing in.")
# Checked when the username does not exist, so a failed login takes about as
# long whether or not the account exists (no username enumeration by timing).
_DUMMY_HASH = generate_password_hash("not-a-real-password-f1lab")


@auth_bp.before_request
def _accounts_gate():
    if current_app.config.get("ACCOUNTS_ENABLED"):
        return None
    if request.endpoint in ("auth.api_me", "auth.api_logout"):
        return None
    return jsonify({"error": ACCOUNTS_OFF_MESSAGE, "accountsEnabled": False}), 503

USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,40}$")
MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 128


def _credentials():
    data = request.get_json(silent=True) or {}
    if any(not isinstance(data.get(k, ""), str) for k in ("username", "password")):
        raise ValidationError("Credentials must be strings.", "username")
    username = data.get("username", "").strip()
    password = str(data.get("password", ""))
    return username, password


def _user_json(user):
    return {"id": user.id, "username": user.username}


@auth_bp.post("/api/auth/login")
@limiter.limit(auth_limit)
def api_login():
    username, password = _credentials()
    user = User.query.filter_by(username=username).first() if USERNAME_RE.match(username) else None
    if user:
        valid = user.check_password(password)
    else:
        check_password_hash(_DUMMY_HASH, password)  # same work as a real check
        valid = False
    if valid:
        session.clear()  # fresh session on sign-in
        session.permanent = True  # expires after PERMANENT_SESSION_LIFETIME
        login_user(user)
        return jsonify({"status": "ok", "user": _user_json(user)})
    log.info("login failed", extra={"fields": {"errorCategory": "auth", "event": "login_failed"}})
    return jsonify({"error": "Invalid username or password."}), 401


@auth_bp.post("/api/auth/register")
@limiter.limit(auth_limit)
def api_register():
    username, password = _credentials()
    if not USERNAME_RE.match(username):
        raise ValidationError("Username must be 3-40 characters: letters, numbers, '.', '_' or '-'.", "username")
    if not (MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH):
        raise ValidationError(f"Password must be {MIN_PASSWORD_LENGTH}-{MAX_PASSWORD_LENGTH} characters.", "password")
    if User.query.filter_by(username=username).first():
        return jsonify({"error": "Username already taken."}), 409

    user = User(username=username)
    user.set_password(password)
    db.session.add(user)
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        if User.query.filter_by(username=username).first():
            return jsonify({"error": "Username already taken."}), 409
        raise
    session.clear()
    session.permanent = True
    login_user(user)
    return jsonify({"status": "ok", "user": _user_json(user)}), 201


@auth_bp.post("/api/auth/logout")
def api_logout():
    logout_user()
    session.clear()
    return jsonify({"status": "ok"})


@auth_bp.get("/api/auth/me")
def api_me():
    enabled = bool(current_app.config.get("ACCOUNTS_ENABLED"))
    if enabled and current_user.is_authenticated:
        return jsonify({"authenticated": True, "user": _user_json(current_user), "accountsEnabled": True})
    return jsonify({"authenticated": False, "user": None, "accountsEnabled": enabled})


# ── Saved replays (the one feature that needs an account) ───────────────

@auth_bp.post("/api/replays/save")
@login_required
def save_replay():
    data = request.get_json(silent=True) or {}
    try:
        raw = str(data.get("year"))
        if not re.fullmatch(r"[0-9]{4}", raw) or not 1950 <= int(raw) <= 2100:
            raise ValueError
        year = int(raw)
    except (TypeError, ValueError):
        raise ValidationError("'year' must be a whole number.", "year")
    for key, limit in (("eventName", 120), ("label", 200)):
        value = data.get(key, "")
        if not isinstance(value, str) or len(value) > limit:
            raise ValidationError(f"{key} must be text up to {limit} characters.", key)
    event_name = data.get("eventName", "").strip()
    label = str(data.get("label", "")).strip()[:200]
    if not event_name:
        raise ValidationError("'eventName' is required.", "eventName")

    replay = SavedReplay(user_id=current_user.id, year=year, event_name=event_name, label=label)
    db.session.add(replay)
    db.session.commit()
    return jsonify({"status": "saved", "id": replay.id}), 201


@auth_bp.get("/api/replays/list")
@login_required
def list_replays():
    replays = (SavedReplay.query.filter_by(user_id=current_user.id)
               .order_by(SavedReplay.created_at.desc()).limit(200).all())
    return jsonify({
        "replays": [
            {
                "id": r.id,
                "year": r.year,
                "eventName": r.event_name,
                "label": r.label,
                "createdAt": r.created_at.isoformat() if r.created_at else None,
            }
            for r in replays
        ]
    })


@auth_bp.delete("/api/replays/delete/<int:replay_id>")
@login_required
def delete_replay(replay_id):
    replay = SavedReplay.query.filter_by(id=replay_id, user_id=current_user.id).first()
    if not replay:
        return jsonify({"error": "Not found."}), 404
    db.session.delete(replay)
    db.session.commit()
    return jsonify({"status": "deleted"})


@auth_bp.route("/api/fantasy/team", methods=["GET", "PUT"])
@login_required
def fantasy_team():
    from models import FantasyTeam
    from routes.fantasy_routes import ModelUnavailable, _context, _unavailable, validate_team

    if request.method == "PUT":
        try:
            entries = _context()[3]
        except ModelUnavailable as exc:
            return _unavailable(exc)
        picks, capped, _, _ = validate_team(request.get_json(silent=True), entries)
        db.session.merge(FantasyTeam(user_id=current_user.id, drivers=picks, budget_mode=capped))
        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            return jsonify(error="Another save finished first. Please retry."), 409
    team = db.session.get(FantasyTeam, current_user.id)
    return jsonify(team={"drivers": team.drivers, "budgetMode": team.budget_mode} if team else None)
