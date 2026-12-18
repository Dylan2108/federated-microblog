import json
from datetime import datetime, timedelta, timezone
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession
from app.domain.entities import utcnow
from app.repositories.tables import deliveries

PENDING = "pending"
DELIVERED = "delivered"
FAILED = "failed"
MAX_ATTEMPTS = 5

def _backoff_seconds(attempts: int) -> int:
    # 2,4,8,16,32... segundos (exponencial, acotado)
    return min(2 ** max(1, attempts), 300)

class DeliveryRepo:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def enqueue(self, delivery_id: str, domain: str, signer_id: str, activity: dict) -> None:
        await self.db.execute(
            deliveries.insert().values(
                id=delivery_id,
                activity_id=activity["id"],
                domain=domain,
                signer_id=signer_id,
                activity=json.dumps(activity, ensure_ascii=False, separators=(",", ":")),
                status=PENDING,
                attempts=0,
                next_attempt_at=utcnow(),
                last_error=None,
                created_at=utcnow()
            )
        )

    async def claim_due(self, limit: int, now: datetime | None = None):
        """Reserva entregas pendientes vencidas (SKIP LOCKED) para procesarlas sin pisar a otro worker.

        Incrementa el intento y pone un lease corto: si el worker muere a mitad, la fila vuelve a
        quedar vencida y se reintenta (la entrega es idempotente por id de actividad).
        """
        now = now or utcnow()
        stmt = (
            select(deliveries)
            .where(deliveries.c.status == PENDING, deliveries.c.next_attempt_at <= now)
            .order_by(deliveries.c.next_attempt_at)
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
        rows = (await self.db.execute(stmt)).mappings().all()
        claimed = []
        for r in rows:
            row = dict(r)
            row["attempts"] = row["attempts"] + 1
            await self.db.execute(
                update(deliveries)
                .where(deliveries.c.id == row["id"])
                .values(attempts=row["attempts"], next_attempt_at=now + timedelta(minutes=5))
            )
            claimed.append(row)
        return claimed

    async def mark_delivered(self, delivery_id: str) -> None:
        await self.db.execute(
            update(deliveries)
            .where(deliveries.c.id == delivery_id)
            .values(status=DELIVERED, last_error=None)
        )

    async def mark_retry(self, delivery_id: str, attempts: int, error: str) -> None:
        if attempts >= MAX_ATTEMPTS:
            await self.db.execute(
                update(deliveries)
                .where(deliveries.c.id == delivery_id)
                .values(status=FAILED, attempts=attempts, last_error=error[:500])
            )
            return
        next_at = utcnow() + timedelta(seconds=_backoff_seconds(attempts))
        await self.db.execute(
            update(deliveries)
            .where(deliveries.c.id == delivery_id)
            .values(status=PENDING, attempts=attempts, next_attempt_at=next_at, last_error=error[:500])
        )