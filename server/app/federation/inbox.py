"""Buzón compartido entre servidores: adaptador de entrada que llama a `services.inbox.receive`.

No es parte del contrato de clientes. Lo usan los adaptadores de `Federation` (los actores Ray en F1,
`HttpFederation` en F2). La firma se valida contra la clave publicada por el actor emisor antes de que
la actividad llegue a `services/inbox.py`.
"""

import base64
import binascii
import hashlib
import hmac
import json
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request

from app.api.deps import get_repos
from app.domain.ports import Repos, ServerUnavailable
from app.core.security import federation_date_is_fresh, verify_federation_request
from app.domain.entities import base_url
from app.services import inbox

router = APIRouter(prefix="/api" ,tags=["federation"])


@router.post("/inbox", status_code=202)
async def receive(request: Request, repos: Repos = Depends(get_repos)) -> dict:
    body = await request.body()
    actor_id = request.headers.get("X-Actor-ID", "")
    timestamp = request.headers.get("X-Activity-Date", "")
    digest_header = request.headers.get("Digest", "")
    signature_header = request.headers.get("Signature", "")
    if not actor_id or not federation_date_is_fresh(timestamp):
        raise HTTPException(401, "Firma de federación ausente o fecha fuera de ventana")
    if not digest_header.startswith("SHA-256=") or not signature_header.startswith("Ed25519"):
        raise HTTPException(401, "Firma de federación ausente o inválida")
    supplied_digest = digest_header.removeprefix("SHA-256=")
    actual_digest = base64.b64encode(hashlib.sha256(body).digest()).decode("ascii")
    if not hmac.compare_digest(supplied_digest, actual_digest):
        raise HTTPException(401, "El cuerpo no coincide con el digest firmado")
    try:
        activity = json.loads(body)
        actor = activity["actor"]
        if not isinstance(actor, dict):
            raise ValueError("actor de actividad inválido")
        actor_domain = actor["domain"]
        if not actor.get("username") or not actor_domain:
            raise ValueError("actor de actividad inválido")
        if not actor.get("id", "").startswith(base_url(actor_domain) + "/users/"):
            raise ValueError("el actor de actividad no pertenece a su dominio")
        signer_url = urlsplit(actor_id)
        signer_domain = signer_url.hostname
        if signer_url.scheme != "http" or signer_url.port != 8000 or signer_url.path.count("/") != 2:
            raise ValueError("identidad firmante inválida")
        if not signer_domain or signer_domain == repos.domain or not signer_url.path.startswith("/users/"):
            raise ValueError("identidad firmante inválida")
        signer_username = signer_url.path.removeprefix("/users/")
        if not signer_username:
            raise ValueError("identidad firmante inválida")
        signature = base64.b64decode(signature_header.removeprefix("Ed25519="), validate=True)
    except (KeyError, TypeError, ValueError, binascii.Error, json.JSONDecodeError) as exc:
        raise HTTPException(401, "Firma de federación inválida") from exc
    try:
        remote_actor = await repos.federation.fetch_actor(signer_domain, signer_username)
    except ServerUnavailable as exc:
        raise HTTPException(401, "No se pudo resolver la clave del actor emisor") from exc
    if not remote_actor or remote_actor.get("id") != actor_id or not remote_actor.get("public_key"):
        raise HTTPException(401, "Actor emisor desconocido")
    if not verify_federation_request(
        remote_actor["public_key"], signature, request.method, request.url.path, timestamp, supplied_digest,
    ):
        raise HTTPException(401, "Firma de federación inválida")
    try:
        await inbox.receive(repos, activity)
    except (KeyError, TypeError) as exc:
        raise HTTPException(400, f"Actividad mal formada: {exc}") from exc
    return {"status": "accepted"}
