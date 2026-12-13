"""Interfaz común de las fuentes de datos (patrón adaptador, Tema 4).

Cada fuente convierte una web distinta (HTML, RSS, JSON embebido) en una lista de
`Elemento`. El resto del robot solo conoce `Elemento`: así se añade una fuente nueva
sin tocar la clasificación, el almacén ni el bot.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Protocol


def ahora_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass(frozen=True)
class Elemento:
    """Un dato recogido por el robot (fase de percepción)."""
    fuente: str          # "seguridad", "versiones", "noticias", "tiendas" o "sesiones"
    id_externo: str      # identificador estable dentro de la fuente (para no duplicar)
    titulo: str
    url: str = ""
    fecha: str = ""      # fecha publicada por la fuente, en ISO 8601 (AAAA-MM-DD o con hora)
    detalle: str = ""
    datos: dict[str, Any] = field(default_factory=dict, compare=False, hash=False)  # datos estructurados (JSON)
    recogido: str = field(default_factory=ahora_iso, compare=False)

    @property
    def clave(self) -> str:
        return f"{self.fuente}:{self.id_externo}"


class Fuente(Protocol):
    nombre: str

    def recoger(self) -> list[Elemento]:
        """Descarga y devuelve los elementos actuales de la fuente.

        Lanza una excepción si la fuente falla: la recogida la registra y sigue
        con las demás fuentes (CA1.2).
        """
        ...
