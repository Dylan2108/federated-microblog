"""Descubrimiento de actores locales: WebFinger y documento de actor.

No es parte del contrato de clientes (`/api`): lo consulta otro servidor antes de entregarle una
actividad, o al resolver un handle remoto. La identidad interna sigue siendo una URL
(`base_url(domain)/users/{nombre}`); aquí se publica junto con la clave pública que el receptor usará
para verificar firmas.
"""

from fastapi import APIRouter, Depends, HTTPException, Query
from app.api.deps import get_repos
from app.domain.entities import Actor, base_url
from app.domain.ports import Repos
from app.schemas.federation import ActorDocumentOut, PublicKeyOut, WebFingerLink, WebFingerOut
from app.services import users

router = APIRouter(tags=["federation"])

ACTOR_TYPE = "Person"
JRD_TYPE = "application/activity+json"
# Buzón compartido: uno por servidor, no por usuario.
INBOX_PATH = "/api/inbox"

async def _local_actor(repos: Repos, username: str) -> Actor:
    actor = await users.get_local(repos, username)
    if actor is None:
        raise HTTPException(404, "Actor no encontrado")
    return actor

@router.get("/.well-known/webfinger", response_model=WebFingerOut)
async def webfinger(resource: str = Query(...), repos: Repos = Depends(get_repos)):
    """`acct:usuario@dominio` (o `usuario` a secas) → URL del documento de actor de este servidor."""
    username, domain = users.parse_handle(resource.removeprefix("acct:"))
    if domain is not None and domain != repos.domain:
        raise HTTPException(404, "Ese actor no es de este servidor")
    actor = await _local_actor(repos, username)
    return WebFingerOut(
        subject=f"acct:{actor.username}@{repos.domain}",
        links=[WebFingerLink(rel="self", type=JRD_TYPE, href=actor.id)]
    )

@router.get("/users/{username}", response_model=ActorDocumentOut)
async def actor_document(username: str, repos: Repos = Depends(get_repos)):
    """Documento del actor: identidad, buzón y clave pública. Nunca la clave privada."""
    actor = await _local_actor(repos, username)
    if not actor.public_key:
        raise HTTPException(409, "El actor no tiene clave pública")
    return ActorDocumentOut(
        id=actor.id,
        type=ACTOR_TYPE,
        preferredUsername=actor.username,
        name=actor.display_name or actor.username,
        inbox=f"{base_url(repos.domain)}{INBOX_PATH}",
        manuallyApprovesFollowers=actor.locked,
        publicKey=PublicKeyOut(
            id=f"{actor.id}#main-key",
            owner=actor.id,
            publicKeyPem=actor.public_key
        ),
    )