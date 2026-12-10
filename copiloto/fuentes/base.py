"""Interfaz común de las fuentes de datos (adaptador de fuentes, R10)."""
from __future__ import annotations
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Protocol


@dataclass(frozen=True)
class Elemento:
    """Un dato recogido por el robot (fase de percepción)."""
    fuente: str          # p. ej. "seguridad", "versiones", "noticias", "tiendas"
    id_externo: str      # identificador estable dentro de la fuente (para deduplicar)
    titulo: str
    url: str = ""
    fecha: str = ""      # fecha publicada por la fuente, tal cual
    detalle: str = ""
    recogido: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat(timespec="seconds"))


class Fuente(Protocol):
    nombre: str

    def recoger(self) -> list[Elemento]:
        """Descarga y devuelve los elementos actuales de la fuente."""
        ...
