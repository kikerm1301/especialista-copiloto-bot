"""Acción (R3): el resumen diario en un único mensaje de Telegram (HTML).

El mensaje agrupa los elementos por prioridad (🔴 → 🏬 → 🟠 → 🟡 → ⚪), con enlace a
la fuente, la familia, la fecha (sin ids: el comando /porque se retiró el 13 dic). Telegram admite como máximo
4096 caracteres por mensaje: si no cabe todo, el resumen corta y añade «… y N más».
"""
from __future__ import annotations

import html
from collections import Counter
from datetime import date, datetime
from typing import Any
from zoneinfo import ZoneInfo

from .almacen import Almacen, hace
from .config import Config
from .modelo import SIGNIFICADO, emoji, etiqueta, nombre_prioridad, orden
from .trazas import fecha_corta, fecha_larga

LIMITE_TELEGRAM = 4096
MAX_TITULO = 200                  # caracteres de título por línea
SIN_CAMBIOS = "✅ Sin cambios desde el último resumen."
NADA_EN_24H = "✅ Nada nuevo en las últimas 24 h."
PIE = ""


def longitud_telegram(texto: str) -> int:
    """Longitud como la cuenta Telegram (unidades UTF-16: un emoji puede valer 2)."""
    return len(texto.encode("utf-16-le")) // 2


def _plural(n: int, singular: str, plural: str) -> str:
    return f"{n} {singular if n == 1 else plural}"


def linea(fila: dict[str, Any], hoy: date | None = None) -> str:
    """'• <a href=…>título</a> · iPhone · 11 dic' (datos externos escapados)."""
    titulo = fila.get("titulo", "")
    if len(titulo) > MAX_TITULO:          # un título enorme no puede bloquear el resumen
        titulo = titulo[:MAX_TITULO - 1] + "…"
    titulo = html.escape(titulo)
    url = fila.get("url") or ""
    if url.startswith(("https://", "http://")):
        titulo = f'<a href="{html.escape(url, quote=True)}">{titulo}</a>'
    extras = []
    if fila.get("familia") and fila["familia"] != "Otros":
        extras.append(html.escape(fila["familia"]))
    fecha = fecha_corta(fila.get("fecha"), hoy)
    if fecha:
        extras.append(fecha)
    return f"• {titulo} · " + " · ".join(extras)


def componer(filas: list[dict[str, Any]], cabecera: str, hoy: date | None = None,
             limite: int = LIMITE_TELEGRAM) -> tuple[str, list[int]]:
    """Construye el mensaje con las filas YA ORDENADAS por prioridad.

    Devuelve (texto, ids incluidos). Si no caben todas, corta y añade «… y N más».
    """
    total = Counter(f["prioridad"] for f in filas)
    reserva = longitud_telegram(f"\n\n… y {len(filas)} más" + PIE)
    texto = cabecera
    incluidos: list[int] = []
    grupo = None
    for f in filas:
        trozo = ""
        if f["prioridad"] != grupo:
            p = f["prioridad"]
            trozo += (f"\n\n<b>{html.escape(etiqueta(p))}</b> ({total[p]}) · "
                      f"<i>{html.escape(SIGNIFICADO.get(p, ''))}</i>")
        trozo += "\n" + linea(f, hoy)
        if longitud_telegram(texto + trozo) + reserva > limite:
            break
        texto += trozo
        grupo = f["prioridad"]
        incluidos.append(f["id"])
    faltan = len(filas) - len(incluidos)
    if faltan:
        texto += f"\n\n… y {faltan} más"
    return texto + PIE, incluidos


def resumen_diario(almacen: Almacen, config: Config | None = None, marcar: bool = True) -> str | None:
    """Resumen de lo pendiente (CA3.1). Sin pendientes: «Sin cambios» o None, según `.env` (CA3.2).

    Con `marcar=True`, los elementos incluidos en el mensaje pasan a notificados. Los que no
    caben siguen pendientes y salen en el resumen siguiente.
    """
    config = config or Config()
    pendientes = almacen.pendientes()          # ya vienen ordenados por prioridad y fecha
    if not pendientes:
        return SIN_CAMBIOS if config.resumen_sin_cambios else None
    hoy = datetime.now(ZoneInfo(config.zona_horaria)).date()
    cabecera = (
        f"📋 <b>Resumen diario</b> · {fecha_larga(hoy)}\n"
        f"{_plural(len(pendientes), 'novedad', 'novedades')} desde el último resumen, por prioridad."
    )
    texto, incluidos = componer(pendientes, cabecera, hoy)
    if marcar:
        almacen.marcar_notificados(incluidos)
    return texto


def resumen_bajo_demanda(almacen: Almacen) -> str:
    """Para `/resumen`: lo recogido en las últimas 24 h, sin marcar nada.

    No incluye el histórico de la línea base (lo anterior a la primera recogida).
    """
    filas = [
        f for f in almacen.buscar(desde_recogido=hace(horas=24), limite=1000)
        if not (f.get("traza") or {}).get("linea_base")
    ]
    if not filas:
        return NADA_EN_24H
    filas.sort(key=lambda f: (f.get("fecha") or "", f["id"]), reverse=True)   # más reciente primero
    filas.sort(key=lambda f: orden(f["prioridad"]))                            # y por prioridad
    cabecera = (
        "📋 <b>Lo nuevo de las últimas 24 h</b>\n"
        f"{_plural(len(filas), 'elemento', 'elementos')}, por prioridad."
    )
    texto, _ = componer(filas, cabecera)
    return texto
