"""Configuración del robot. Lee `.env` (R7: el token solo vive en `.env`)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

RAIZ = Path(__file__).resolve().parent.parent          # carpeta robot/
RUTA_ENV = RAIZ / ".env"


def _si_no(valor: str | None, defecto: bool) -> bool:
    if valor is None or valor.strip() == "":
        return defecto
    return valor.strip().lower() in {"si", "sí", "s", "true", "1", "yes", "y"}


def _chats(valor: str | None) -> frozenset[int]:
    if not valor:
        return frozenset()
    ids = set()
    for trozo in valor.replace(";", ",").split(","):
        trozo = trozo.strip()
        if trozo:
            ids.add(int(trozo))
    return frozenset(ids)


@dataclass(frozen=True)
class Config:
    telegram_token: str = ""
    chats_autorizados: frozenset[int] = field(default_factory=frozenset)   # CA7.2
    intervalo_recogida_min: int = 60                                       # CA1.4
    hora_resumen: str = "09:00"                                            # CA3.1
    resumen_sin_cambios: bool = True      # CA3.2: True = envía "Sin cambios"; False = no envía nada
    zona_horaria: str = "Europe/Madrid"
    ruta_bd: Path = RAIZ / "datos" / "copiloto.db"
    dias_novedad_inicial: int = 7         # en la primera recogida, lo anterior a N días es histórico

    @property
    def hora_resumen_tupla(self) -> tuple[int, int]:
        h, m = self.hora_resumen.strip().split(":")
        return int(h), int(m)


def cargar(ruta_env: Path | None = None) -> Config:
    """Carga la configuración desde `.env` y las variables de entorno."""
    load_dotenv(ruta_env or RUTA_ENV, override=False)
    ruta_bd = os.getenv("RUTA_BD")
    return Config(
        telegram_token=os.getenv("TELEGRAM_TOKEN", "").strip(),
        chats_autorizados=_chats(os.getenv("CHATS_AUTORIZADOS")),
        intervalo_recogida_min=int(os.getenv("INTERVALO_RECOGIDA_MIN", "60")),
        hora_resumen=os.getenv("HORA_RESUMEN", "09:00").strip(),
        resumen_sin_cambios=_si_no(os.getenv("RESUMEN_SIN_CAMBIOS"), True),
        zona_horaria=os.getenv("ZONA_HORARIA", "Europe/Madrid").strip(),
        ruta_bd=Path(ruta_bd) if ruta_bd else RAIZ / "datos" / "copiloto.db",
        dias_novedad_inicial=int(os.getenv("DIAS_NOVEDAD_INICIAL", "7")),
    )
