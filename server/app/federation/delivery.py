"""Federación nativa: entrega directa por HTTP y actores remotos por WebFinger.

Sustituye la llamada remota de Ray. `deliver` hace un POST síncrono al buzón del servidor destino, pero
la entrega sigue siendo de mejor esfuerzo: si falla, la acción local ya está aplicada y sólo se registra
(el cliente no ve el fallo).
`fetch_actor` es síncrona y sí propaga el fallo: resuelve el handle con WebFinger, descarga el documento
de actor y lo traduce al formato interno que espera `services.activities.remote_actor`.
"""

import logging
import base64
import hashlib
import json
import time
import httpx
from app.core.log import request_id
from app.core.security import sign_federation_request
from app.domain.entities import base_url
from app.domain.ports import Federation, ServerUnavailable

log = logging.getLogger(__name__)

TIMEOUT_SECONDS = 5.0
INBOX_PATH = "/api/inbox"

class HttpFederation:
    """Implementación del puerto `Federation` con HTTP (`httpx`).

    `transport` sólo se usa en los tests, para hablar con servidores en memoria sin abrir puertos.
    """
    def __init__(self, timeout: float = TIMEOUT_SECONDS, transport: httpx.AsyncBaseTransport | None = None):
        self._timeout = timeout
        self._transport = transport

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(timeout=self._timeout, transport=self._transport)

    async def send_once(
            self, domain: str, activity: dict, private_key: str, signer_id: str,
            *, attempt: int = 1, client: httpx.AsyncClient | None = None,
    ) -> int:
        """Un intento de entrega firmado. Lanza httpx.HTTPError/ValueError si falla."""
        body = json.dumps(activity, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        timestamp = str(int(time.time()))
        digest = base64.b64encode(hashlib.sha256(body).digest()).decode("ascii")
        signature = sign_federation_request(private_key, "POST", INBOX_PATH, timestamp, digest)
        headers = {
            "Content-Type": "application/json",
            "X-Request-ID": request_id.get(),
            "X-Actor-ID": signer_id,
            "X-Activity-Date": timestamp,
            "Digest": f"SHA-256={digest}",
            "Signature": f"Ed25519={base64.b64encode(signature).decode('ascii')}",
        }
        owns = client is None
        client = client or self._client()
        try:
            response = await client.post(f"{base_url(domain)}{INBOX_PATH}", content=body, headers=headers)
            response.raise_for_status()
            return response.status_code
        finally:
            if owns:
                await client.aclose()
    

    async def deliver(self, domain: str, activity: dict, private_key: str | None = None, signer_id: str | None = None) -> None:
        info = {"activity_id": activity["id"], "to": domain, "attempt": 1, "transport": "http"}
        log.info("delivery_attempt", extra=info)
        if not private_key or not signer_id:
            log.warning("delivery_failed", extra={**info, "error": "MissingSigningKey"})
            return
        try:
            status = await self.send_once(domain, activity, private_key, signer_id)
        except (httpx.HTTPError, ValueError) as exc:
            log.warning("delivery_failed", extra={**info,  "error": type(exc).__name__})
            return
        log.info("delivery_succeeded", extra={**info, "status": status})

    async def fetch_actor(self, domain: str, username: str) -> dict | None:
        try:
            async with self._client() as client:
                href = await _actor_href(client, domain, username)
                if href is None:
                    return None
                document = await client.get(href)
        except httpx.HTTPError as exc:
            raise ServerUnavailable(domain) from exc
        if document.status_code == 404:
            return None
        if document.status_code != 200:
            raise ServerUnavailable(f"{domain}: {document.status_code}")
        return _to_internal(document.json(), domain)


async def _actor_href(client: httpx.AsyncClient, domain: str, username: str) -> str | None:
    """URL del documento de actor según WebFinger, o None si ese usuario no existe."""
    response = await client.get(
        f"{base_url(domain)}/.well-known/webfinger",
        params={"resource": f"acct:{username}@{domain}"}
    )
    if response.status_code == 404:
        return None
    response.raise_for_status()
    for link in response.json().get("links", []):
        if link.get("rel") == "self" and link.get("href"):
            return link["href"]
    return None

def _to_internal(document: dict, domain: str) -> dict:
    """Documento de actor → dict que espera `services.activities.remote_actor`."""
    key = document.get("publicKey") or {}
    username = document["preferredUsername"]
    return {
        "id": document["id"],
        "username": username,
        "domain": domain,
        "display_name": document.get("name") or username,
        "locked": bool(document.get("manuallyApprovesFollowers")),
        "public_key": key.get("publicKeyPem")
    }