from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.dialects.postgresql import insert
from app.domain.entities import utcnow
from app.repositories.tables import received_activities

class ActivityRepo:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def claim(self, activity_id: str) -> bool:
        """Inserta el id con ON CONFLICT; concurrentes sólo permiten procesar a un receptor."""
        statement = (
            insert(received_activities)
            .values(id=activity_id, received=utcnow())
            .on_conflict_do_nothing(index_elements=[received_activities.c.id])
            .returning(received_activities.c.id)
        )
        result = await self.db.execute(statement)
        return result.scalar_one_or_none() is not None