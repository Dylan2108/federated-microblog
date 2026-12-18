from typing import Protocol

class DeliveryRepo(Protocol):
    async def enqueue(self, delivery_id: str, domain: str, signer_id: str, activity: dict) -> None: ...