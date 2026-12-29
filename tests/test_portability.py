import gzip
from zipfile import ZipFile

import pytest


def test_neon_requires_verified_tls():
    from config import database_uri
    from sqlalchemy.engine import make_url

    url = make_url(
        database_uri("postgresql://test@ep-demo.neon.tech/test?sslmode=disable")
    )
    assert url.query["sslmode"] == "verify-full"
    assert url.query["sslrootcert"] == "system"
    assert url.query["channel_binding"] == "require"


def test_neon_migration_uses_direct_host_and_preserves_tls():
    from config import database_uri
    from sqlalchemy.engine import make_url

    pooled = "postgresql://test@ep-demo-pooler.us-east-2.aws.neon.tech/test"
    normal = make_url(database_uri(pooled))
    direct = make_url(database_uri(normal.render_as_string(), neon_direct=True))
    assert normal.host == "ep-demo-pooler.us-east-2.aws.neon.tech"
    assert direct.host == "ep-demo.us-east-2.aws.neon.tech"
    assert direct.query == normal.query

    generic = "postgresql://test@example-pooler.local/test"
    assert (
        make_url(database_uri(generic, neon_direct=True)).host == "example-pooler.local"
    )


def test_bad_bundle_does_not_write(tmp_path, monkeypatch):
    from scripts import replay_bundle

    target = tmp_path / "dest"
    monkeypatch.setattr(replay_bundle, "PRECOMPUTED_DIR", str(target))
    path = tmp_path / "bundle.zip"
    with ZipFile(path, "w") as archive:
        archive.writestr("../untrusted", "bad")
    for expected in ("wrong", replay_bundle.digest(path)):
        with pytest.raises(ValueError):
            replay_bundle.install(path, expected)
    assert not (tmp_path / "untrusted").exists()


def test_packed_replay_negotiates_encoding(client, tmp_path, monkeypatch):
    from routes import replay_routes

    monkeypatch.setattr(replay_routes, "PRECOMPUTED_DIR", str(tmp_path))
    folder = tmp_path / "packed"
    folder.mkdir()
    content = b'{"fidelity":"full_telemetry"}'
    (folder / "replay_v4_2024_1_R_sr5-0.json.gz").write_bytes(gzip.compress(content))
    url = "/api/replay/telemetry?year=2024&round=1"
    assert client.get(url).data == content
    response = client.get(url, headers={"Accept-Encoding": "gzip"})
    assert response.headers["Content-Encoding"] == "gzip"
    assert gzip.decompress(response.data) == content
    assert client.get(url + "&chunk=1").status_code == 503
    assert client.get(url + "&chunk=2").status_code == 404


def test_team_is_private_and_invalid_update_preserves_draft(client):
    assert client.get("/api/fantasy/team").status_code == 401
    assert (
        client.post(
            "/api/auth/register",
            json={"username": "probetest", "password": "Example-account-54!"},
        ).status_code
        == 201
    )
    entries = client.get("/api/fantasy/drivers").get_json()["drivers"]
    draft = {"drivers": [row["driver"] for row in entries[:5]], "budgetMode": False}
    assert client.put("/api/fantasy/team", json=draft).status_code == 200
    assert client.put("/api/fantasy/team", json={"drivers": []}).status_code == 400
    assert client.get("/api/fantasy/team").get_json()["team"] == draft
