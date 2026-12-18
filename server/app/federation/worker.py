"""Worker de entregas salientes.

Consume la cola `deliveries` con SELECT ... FOR UPDATE SKIP LOCKED. Cada entrega se firma en el
momento del intento (la fecha forma parte de la firma) y se envía por HTTP. Si falla, se reintenta
con backoff exponencial hasta MAX_ATTEMPTS; después queda `failed`.
"""

import asyncio
import json
import logging
import httpx
from app.core.db import async_session
from app.federation.delivery import TIMEOUT_SECONDS
from app.repositories.actors import ActorRepo
from app.repositories.deliveries import DeliveryRepo, DELIVERED, FAILED, PENDING

log = logging.getLogger(__name__)

BATCH_SIZE = 20
POLL_SECONDS = 2.0

from app.federation.delivery import HttpFederation

async def deliver_once(client: httpx.AsyncClient, row: dict, private_key: str) -> None:
    activity = json.loads(row["activity"])
    sender = HttpFederation()
    await sender.send_once(row["domain"], activity, private_key, row["signer_id"], client=client)

async def process_due_once(transport: httpx.AsyncBaseTransport | None = None) -> int:
    """Procesa un lote de entregas vencidas. Devuelve cuántas se intentaron."""
    async with async_session() as db:
        repo = DeliveryRepo(db)
        rows = await repo.claim_due(BATCH_SIZE)
        await db.commit()
        if not rows:
            return 0

    processed = 0
    async with httpx.AsyncClient(timeout=TIMEOUT_SECONDS, transport=transport) as client:
        for row in rows:
            processed += 1
            info = {
                "delivery_id": row["id"], "activity_id": row["activity_id"],
                "to": row["domain"], "attempt": row["attempts"], "transport": "http",
            }
            log.info("delivery_attempt", extra=info)
            async with async_session() as db:
                actors = ActorRepo(db)
                deliveries = DeliveryRepo(db)
                actor = await actors.get(row["signer_id"])
                if actor is None or not actor.private_key:
                    await deliveries.mark_retry(row["id"], row["attempts"], "MissingSigningKey")
                    await db.commit()
                    log.warning("delivery_failed", extra={**info, "error": "MissingSigningKey"})
                    continue
                try:
                    await deliver_once(client, row, actor.private_key)
                except (httpx.HTTPError, ValueError) as exc:
                    await deliveries.mark_retry(row["id"], row["attempts"], type(exc).__name__)
                    await db.commit()
                    log.warning("delivery_failed", extra={**info, "error": type(exc).__name__})
                    continue
                await deliveries.mark_delivered(row["id"])
                await db.commit()
                log.info("delivery_succeeded", extra=info)

    return processed

async def run_forever(stop: asyncio.Event, transport: httpx.AsyncBaseTransport | None = None) -> None:
    while not stop.is_set():
        try:
            n = await process_due_once(transport=transport)
        except Exception:
            log.exception("delivery_worker_error")
            n = 0
        if n == 0:
            try:
                await asyncio.wait_for(stop.wait(), timeout=POLL_SECONDS)
            except asyncio.TimeoutError:
                pass