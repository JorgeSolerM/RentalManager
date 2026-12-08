"""Boundary for future scheduled delivery. No scheduler, network client or enabled transport."""
from dataclasses import dataclass
from typing import Protocol
@dataclass(frozen=True)
class DeliveryRequest:
 message_id:str
 channel:str
 idempotency_key:str
class DeliveryTransport(Protocol):
 def dispatch(self,request:DeliveryRequest):...
class DisabledTransport:
 def dispatch(self,request:DeliveryRequest):
  raise RuntimeError('El envío automático no está habilitado.')
def transport():return DisabledTransport()
# A future adapter must recheck authorization, recipient and reviewed content,
# enforce idempotency, and cryptographically validate provider receipts before
# writing CommunicationReceipt. Browser opens/copies never produce a receipt.
