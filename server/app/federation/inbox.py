"""Buzón compartido entre servidores: adaptador de entrada que llama a `services.inbox.receive`.

No es parte del contrato de clientes. Lo usan los adaptadores de `Federation` (los actores Ray en F1,
`HttpFederation` en F2). La lógica está en `services/inbox.py`; aquí sólo se valida el JSON y se llama
al service. La autenticación de las actividades llegará con las firmas Ed25519.
"""

from fastapi import APIRouter, Depends, HTTPException

from app.api.deps import get_repos
from app.domain.ports import Repos
from app.services import inbox

router = APIRouter(prefix="/api" ,tags=["federation"])


@router.post("/inbox", status_code=202)
async def receive(activity: dict, repos: Repos = Depends(get_repos)) -> dict:
    try:
        await inbox.receive(repos, activity)
    except (KeyError, TypeError) as exc:
        raise HTTPException(400, f"Actividad mal formada: {exc}") from exc
    return {"status": "accepted"}
