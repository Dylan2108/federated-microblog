"""Contrato: operaciones entre servidores distintos.

Los efectos son eventuales: las aserciones usan `eventually` en lugar de suponer que la entrega ya
terminó cuando responde la petición local. Estos tests validan la federación del prototipo Ray (F1);
la versión nativa usará el mismo fichero sin cambios en cuanto tenga su adaptador de `Federation`
(F2). Hasta entonces el servidor HTTP responde 503 a los handles remotos.
"""

import uuid

from conftest import eventually


def unique(text: str) -> str:
    return f"{text}-{uuid.uuid4().hex[:8]}"


def test_remote_profile_and_follow(user):
    ana, beto = user("a"), user("b")

    profile = ana.http.get(f"/users/{beto.handle}")
    assert profile.status_code == 200, profile.text
    assert profile.json()["is_local"] is False

    follow = ana.http.post(f"/users/{beto.handle}/follow")
    assert follow.status_code == 200, follow.text
    assert follow.json()["state"] in ("pending", "accepted")
    eventually(
        lambda: beto.username in [u["username"] for u in ana.http.get(f"/users/{ana.username}/following").json()]
    )

    content = unique("remota")
    beto.post(content)
    eventually(lambda: content in ana.home())


def test_remote_followers_note_only_reaches_accepted_follower(user):
    ana, beto, carla = user("a"), user("b"), user("a")
    secret = unique("secreta-remota")
    note = beto.post(secret, "followers")
    assert secret not in ana.home()

    ana.http.post(f"/users/{beto.handle}/follow")
    eventually(lambda: secret in ana.home())  # backfill tras la aceptación
    assert secret not in carla.home()
    assert ana.http.get("/notes", params={"id": note["id"]}).json()["content"] == secret
    assert carla.http.get("/notes", params={"id": note["id"]}).status_code == 404


def test_remote_delete_removes_note_from_follower_home(user):
    ana, beto = user("a"), user("b")
    ana.http.post(f"/users/{beto.handle}/follow")
    content = unique("borrar-remoto")
    note = beto.post(content)
    eventually(lambda: content in ana.home())

    assert beto.http.delete("/notes", params={"id": note["id"]}).status_code == 204
    eventually(lambda: content not in ana.home())
    assert ana.http.get("/notes", params={"id": note["id"]}).status_code == 404


def test_remote_unfollow_removes_authors_notes(user):
    ana, beto = user("a"), user("b")
    ana.http.post(f"/users/{beto.handle}/follow")
    content = unique("dejada-remota")
    beto.post(content)
    eventually(lambda: content in ana.home())

    assert ana.http.delete(f"/users/{beto.handle}/follow").status_code == 204
    eventually(lambda: content not in ana.home())


def test_unknown_server_returns_503(user):
    resp = user().http.get("/users/ana@servidor-inexistente")
    assert resp.status_code == 503, resp.text
