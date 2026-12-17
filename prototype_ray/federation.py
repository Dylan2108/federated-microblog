"""Federación del prototipo: el puerto `Federation` implementado con actores Ray.

No hay HTTP entre servidores: `deliver` llama al método `handle` del actor destino con la misma
petición que recibiría su API (`POST /api/inbox`), y `fetch_actor` le pide `GET /api/users/{username}`. Ray
resuelve el actor por su nombre (el dominio), serializa los argumentos y los entrega en su worker.

Es una entrega de mejor esfuerzo: si el actor no existe o muere se registra el fallo y la operación
local continúa. No hay reintentos aquí (los añadirá la cola persistente de la F2); por eso `attempt`
siempre vale 1. Cada entrega deja en el log el id de la actividad, el de la task de Ray que la envía,
el intento, el pid del worker y el inicio y el fin (o el fallo), para correlacionar aplicación y runtime.
"""

import json
import logging
import os

import ray

from app.domain.ports import Federation, ServerUnavailable

log = logging.getLogger(__name__)


class RayFederation:
    async def deliver(
        self, domain: str, activity: dict, private_key: str | None = None, signer_id: str | None = None
    ) -> None:
        ctx = ray.get_runtime_context()
        info = {
            "activity_id": activity["id"],
            "to": domain,
            "task_id": ctx.get_task_id(),
            "pid": os.getpid(),
            "attempt": 1,
        }
        log.info("ray_delivery", extra={**info, "phase": "start"})
        try:
            node = _actor(domain)
            status, _, _ = await node.handle.remote(
                "POST", "api/inbox", {"content-type": "application/json"}, json.dumps(activity).encode()
            )
            if status >= 400:
                raise ServerUnavailable(f"{domain}: {status}")
        except (ValueError, ServerUnavailable, ray.exceptions.RayError) as exc:
            log.warning("ray_delivery", extra={**info, "phase": "error", "error": type(exc).__name__})
            return  # best effort: la acción local ya está aplicada
        log.info("ray_delivery", extra={**info, "phase": "end", "status": status})

    async def fetch_actor(self, domain: str, username: str) -> dict | None:
        try:
            node = _actor(domain)
            status, _, body = await node.handle.remote("GET", f"/api/users/{username}", {}, b"")
        except (ValueError, ray.exceptions.RayError) as exc:
            raise ServerUnavailable(domain) from exc
        if status == 404:
            return None
        if status != 200:
            raise ServerUnavailable(f"{domain}: {status}")
        return json.loads(body)


def _actor(domain: str):
    """El actor del dominio, sólo si ya existe: crearlo aquí podría esperar para siempre a un worker
    que no está (un dominio inventado no tiene recurso asignado). Importación diferida porque
    `node.py` importa esta clase al crear los actores.
    """
    from prototype_ray.node import NAMESPACE

    try:
        return ray.get_actor(domain, namespace=NAMESPACE)
    except ValueError as exc:
        raise ServerUnavailable(domain) from exc
