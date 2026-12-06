"""Formato de los documentos de descubrimiento que publica cada servidor (F2).

Son documentos servidor→servidor, no parte del contrato con clientes. Se usa la forma habitual del
protocolo (JRD para WebFinger y documento de actor con `publicKey`) sin afirmar compatibilidad con
ActivityPub.
"""

from pydantic import BaseModel

class WebFingerLink(BaseModel):
    rel: str
    type: str
    href: str

class WebFingerOut(BaseModel):
    subject: str
    links: list[WebFingerLink]

class PublicKeyOut(BaseModel):
    id: str
    owner: str
    publicKeyPem: str

class ActorDocumentOut(BaseModel):
    id: str
    type: str
    preferredUsername: str
    name: str
    inbox: str
    manuallyApprovesFollowers: bool
    publicKey: PublicKeyOut