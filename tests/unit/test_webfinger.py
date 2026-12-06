"""Descubrimiento federado: WebFinger y documento de actor, sobre la app compartida (estado en memoria)."""
import asyncio
import json
from prototype_ray.server import InMemoryServer

run = asyncio.run

def call(server, method, url, body=None, token=None):
    headers = {"content-type": "application/json"}
    if token:
        headers["authorization"] = f"Bearer {token}"
    status, _, raw = run(server.handle(method, url, headers, json.dumps(body).encode() if body else b""))
    return status, json.loads(raw) if raw else None

def register(server, username):
    call(server, "POST", "/api/register", {"username": username, "password": "secreto1"})
    return call(server, "POST", "/api/login", {"username": username, "password": "secreto1"})[1]["token"]

def test_webfinger_points_to_the_actor_id():
    server = InMemoryServer("server-a")
    register(server, "ana")
    status, doc = call(server, "GET", "/.well-known/webfinger?resource=acct:ana@server-a")
    assert status == 200
    assert doc == {
        "subject": "acct:ana@server-a",
        "links": [
            {"rel": "self", "type": "application/activity+json", "href": "http://server-a:8000/users/ana"}
        ]
    }

def test_webfinger_accepts_a_bare_username():
    server = InMemoryServer("server-a")
    register(server, "ana")
    assert call(server, "GET", "/.well-known/webfinger?resource=acct:ana")[0] == 200

def test_actor_document_exposes_inbox_and_public_key_but_not_private_key():
    server = InMemoryServer("server-a")
    register(server, "ana")
    status, doc = call(server, "GET", "/users/ana")
    assert status == 200
    assert doc["id"] == "http://server-a:8000/users/ana"
    assert doc["type"] == "Person"
    assert doc["preferredUsername"] == "ana"
    assert doc["name"] == "ana"
    assert doc["inbox"] == "http://server-a:8000/api/inbox"
    assert doc["manuallyApprovesFollowers"] is False
    assert doc["publicKey"]["owner"] == doc["id"]
    assert doc["publicKey"]["id"] == "http://server-a:8000/users/ana#main-key"
    assert doc["publicKey"]["publicKeyPem"].startswith("-----BEGIN PUBLIC KEY-----")
    assert "PRIVATE KEY" not in json.dumps(doc)

def test_locked_account_is_announced_in_the_actor_document():
    server = InMemoryServer("server-a")
    token = register(server, "ana")
    assert call(server, "PATCH", "/api/me", {"locked": True}, token=token)[0] == 200
    assert call(server, "GET", "/users/ana")[1]["manuallyApprovesFollowers"] is True

def test_unknown_actor_or_foreign_domain_is_not_found():
    server = InMemoryServer("server-a")
    register(server, "ana")
    assert call(server, "GET", "/.well-known/webfinger?resource=acct:nadie@server-a")[0] == 404
    assert call(server, "GET", "/.well-known/webfinger?resource=acct:ana@server-b")[0] == 404
    assert call(server, "GET", "/users/nadie")[0] == 404

def test_a_remote_actor_cached_here_is_not_published_as_local():
    server = InMemoryServer("server-a")
    # Un actor de server-b cacheado en server-a no debe responder en /users/ana de server-a.
    from app.domain.entities import Actor

    run(server.repos.actors.add(Actor(id="http://server-b:8000/users/ana", username="ana", domain="server-b")))
    assert call(server, "GET", "/users/ana")[0] == 404