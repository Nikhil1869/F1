"""Run against a migrated, disposable PostgreSQL database. Creates unique synthetic accounts."""

import argparse
import os
import secrets
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from sqlalchemy import inspect


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--marker", type=Path)
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    require(
        os.environ.get("DATABASE_URL", "").startswith(("postgresql", "postgres:")),
        "Use PostgreSQL",
    )
    require(
        os.environ.get("F1LAB_TEST_DATABASE") == "yes", "Opt in on an isolated database"
    )
    os.environ.update(
        APP_ENV="production",
        SECRET_KEY=secrets.token_hex(32),
        ACCOUNTS_ENABLED="true",
        PREWARM_ON_START="false",
    )
    from app import app
    from models import FantasyTeam, User, db

    with app.app_context():
        require(inspect(db.engine).get_indexes("saved_replay"), "Missing replay index")
        if args.verify:
            user = User.query.filter_by(username=args.marker.read_text()).one()
            require(
                [r.event_name for r in user.saved_replays] == ["China"],
                "Replay did not persist",
            )
            require(
                len(db.session.get(FantasyTeam, user.id).drivers) == 5,
                "Fantasy recovery",
            )
            print("Saved replay, fantasy team and owner recovered")
            return
    username = "probe_" + secrets.token_hex(8)
    credentials = dict(username=username, password=secrets.token_urlsafe(24))
    base = "https://localhost/api/"
    owner, other = app.test_client(), app.test_client()
    require(owner.get(base + "ready").status_code == 200, "Database readiness")

    def register(i):
        return (
            app.test_client()
            .post(
                base + "auth/register",
                json=credentials,
                environ_overrides={"REMOTE_ADDR": f"192.0.2.{i}"},
            )
            .status_code
        )

    with ThreadPoolExecutor(3) as pool:
        require(
            sorted(pool.map(register, range(1, 4))) == [201, 409, 409], "Duplicate race"
        )
    require(
        owner.post(base + "auth/login", json=credentials).status_code == 200, "Login"
    )
    saved = owner.post(base + "replays/save", json=dict(year=2024, eventName="China"))
    require(saved.status_code == 201, "Save")
    pool = owner.get(base + "fantasy/drivers").json["drivers"]
    draft = {"drivers": [item["driver"] for item in pool[:5]], "budgetMode": False}
    require(
        owner.put(base + "fantasy/team", json=draft).status_code == 200, "Draft save"
    )
    require(
        owner.put(base + "fantasy/team", json={"drivers": []}).status_code == 400,
        "Validation",
    )
    require(owner.get(base + "fantasy/team").json["team"] == draft, "Draft unchanged")
    credentials["username"] += "_other"
    require(
        other.post(base + "auth/register", json=credentials).status_code == 201,
        "Second account",
    )
    require(other.get(base + "fantasy/team").json["team"] is None, "Draft isolation")
    require(other.get(base + "replays/list").json["replays"] == [], "Isolation")
    require(
        other.delete(base + "replays/delete/" + str(saved.json["id"])).status_code
        == 404,
        "Ownership",
    )
    require(len(owner.get(base + "replays/list").json["replays"]) == 1, "List")
    if args.marker:
        args.marker.write_text(username)
    print(
        "PostgreSQL readiness, concurrent registration, login, save and ownership passed"
    )


if __name__ == "__main__":
    main()
