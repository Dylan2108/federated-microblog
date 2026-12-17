from typing import Protocol

class ActivityRepo(Protocol):
    """Ids de las actividades ya recibidas de otros servidores: hacen idempotente la recepción."""
    async def claim(self, activity_id: str) -> bool:
        """Registra el id de forma atómica; True sólo para la primera entrega."""
        ...