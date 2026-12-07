"""Federación nativa (F2.3): entrega HTTP directa y resolución de actores por WebFinger.

Se habla con servidores en memoria a través de un `httpx.MockTransport`: mismo código que en Docker,
sin abrir puertos.
"""

import asyncio
import json

import httpx
import pytest

from app.domain.ports import ServerUnavailable
from app.federation.delivery import HttpFederation
from prototype_ray.server import InMemoryServer

run = asyncio.run


def _transport(apps: dict[str, object]) -> httpx.MockTransport:
    """Enruta cada petición al servidor en memoria cuyo `--name` coincide con el host."""
    transports = {host: httpx.ASGITransport(app=app) for host, app in apps.items()}

    async def handler(request: httpx.Request) -> httpx.Response:
        transport = transports.get(request.url.host)
        if transport is None:
            raise httpx.ConnectError("sin ruta", request=request)
        return await transport.handle_async_request(request)

    return httpx.MockTransport(handler)


async def _register(server: InMemoryServer, username: str) -> None:
    body = json.dumps({"username": username, "password": "secreto1"}).encode()
    status, _, raw = await server.handle("POST", "/api/register", {"content-type": "application/json"}, body)
    assert status == 201, raw


def _create_activity() -> dict:
    actor = {
        "id": "http://server-a:8000/users/ana", "username": "ana", "domain": "server-a",
        "display_name": "ana", "locked": False, "public_key": None,
    }
    return {
        "id": "http://server-a:8000/activities/1",
        "type": "Create",
        "actor": actor,
        "object": {
            "type": "Note",
            "id": "http://server-a:8000/notes/1",
            "attributedTo": actor,
            "content": "hola",
            "visibility": "public",
            "published": "2026-12-03T00:00:00+00:00",
            "updated": None,
        },
    }


def test_fetch_actor_resolves_the_document_through_webfinger():
    remote = InMemoryServer("server-b")
    run(_register(remote, "beto"))
    federation = HttpFederation(transport=_transport({"server-b": remote.app}))

    data = run(federation.fetch_actor("server-b", "beto"))

    assert data["id"] == "http://server-b:8000/users/beto"
    assert data["username"] == "beto"
    assert data["domain"] == "server-b"
    assert data["locked"] is False
    assert data["public_key"].startswith("-----BEGIN PUBLIC KEY-----")


def test_fetch_actor_returns_none_for_an_unknown_user():
    remote = InMemoryServer("server-b")
    federation = HttpFederation(transport=_transport({"server-b": remote.app}))
    assert run(federation.fetch_actor("server-b", "nadie")) is None


def test_fetch_actor_raises_when_the_server_does_not_answer():
    federation = HttpFederation(transport=_transport({}))
    with pytest.raises(ServerUnavailable):
        run(federation.fetch_actor("server-b", "beto"))


def test_deliver_posts_the_activity_to_the_remote_inbox():
    remote = InMemoryServer("server-b")
    federation = HttpFederation(transport=_transport({"server-b": remote.app}))

    run(federation.deliver("server-b", _create_activity()))

    assert "http://server-a:8000/notes/1" in remote.repos.notes.by_id
    assert "http://server-a:8000/users/ana" in remote.repos.actors.by_id


def test_deliver_is_idempotent_for_the_same_activity_id():
    remote = InMemoryServer("server-b")
    federation = HttpFederation(transport=_transport({"server-b": remote.app}))
    activity = _create_activity()

    run(federation.deliver("server-b", activity))
    run(federation.deliver("server-b", activity))

    assert list(remote.repos.notes.by_id) == ["http://server-a:8000/notes/1"]


def test_deliver_does_not_raise_when_the_remote_is_down():
    federation = HttpFederation(transport=_transport({}))
    run(federation.deliver("server-b", _create_activity()))  # mejor esfuerzo: no lanza
