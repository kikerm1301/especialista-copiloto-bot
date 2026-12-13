"""Auditabilidad (R6): la traza de cada elemento (CA6.1) y su explicación en lenguaje claro.

La traza se guarda con el elemento en SQLite en el momento de decidir: conserva las reglas
que se aplicaron entonces, aunque la tabla de reglas cambie después. Desde la v1.2 de
SPEC.md ningún comando de Telegram muestra la traza (el comando /porque se retiró):
`explicar` la convierte en texto claro para auditarla y la usan los tests de CA6.1.

También contiene los formatos de fecha en español que usan el resumen y las estadísticas.
"""
from __future__ import annotations

import html
import json
from datetime import date, datetime
from typing import TYPE_CHECKING, Any
from zoneinfo import ZoneInfo

from .modelo import emoji, nombre_prioridad

if TYPE_CHECKING:
    from .clasificador import Clasificacion
    from .fuentes.base import Elemento

MESES = ("ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic")

NOMBRE_FUENTE = {
    "seguridad": "Actualizaciones de seguridad de Apple (support.apple.com/100100)",
    "versiones": "Versiones de software de Apple Developer (RSS)",
    "noticias": "Apple Newsroom (RSS)",
    "tiendas": "Página de la tienda en apple.com/es/retail",
    "sesiones": "Today at Apple (apple.com/es/today)",
}


# ------------------------------------------------------------------------- fechas
def leer_fecha(texto: Any) -> date | None:
    """'2026-12-11' o '2026-12-11T10:00:00+01:00' → date. None si no es una fecha."""
    try:
        return date.fromisoformat(str(texto)[:10])
    except (TypeError, ValueError):
        return None


def fecha_corta(texto: Any, hoy: date | None = None) -> str:
    """'2026-12-11' → '11 dic' (con el año si no es el año en curso). '' si no hay fecha."""
    d = leer_fecha(texto)
    if d is None:
        return ""
    hoy = hoy or date.today()
    corta = f"{d.day} {MESES[d.month - 1]}"
    return corta if d.year == hoy.year else f"{corta} {d.year}"


def fecha_larga(d: date) -> str:
    """date(2026, 12, 11) → '11 dic 2026'."""
    return f"{d.day} {MESES[d.month - 1]} {d.year}"


def momento_local(iso: str, zona: str = "Europe/Madrid") -> str:
    """Instante ISO (UTC) → '12 dic 2026, 21:05' en la zona horaria indicada."""
    try:
        momento = datetime.fromisoformat(iso)
    except (TypeError, ValueError):
        return str(iso or "")
    if momento.tzinfo is not None:
        momento = momento.astimezone(ZoneInfo(zona))
    return f"{fecha_larga(momento.date())}, {momento:%H:%M}"


# -------------------------------------------------------------------------- traza
def construir_traza(
    e: Elemento,
    clasificacion: Clasificacion,
    *,
    linea_base: bool = False,
    alerta: bool = False,
) -> dict[str, Any]:
    """Traza de un elemento (CA6.1): fuente, url, fechas, reglas aplicadas, familia y prioridad.

    `linea_base`: se guardó como histórico en la primera recogida de su fuente (no avisa).
    `alerta`: el robot decidió avisar al momento (🔴 nuevo o 🏬 cambio de horario).
    """
    return {
        "fuente": e.fuente,
        "id_externo": e.id_externo,
        "url": e.url,
        "fecha_publicada": e.fecha,
        "recogido": e.recogido,
        "reglas": list(clasificacion.reglas),
        "familia": clasificacion.familia,
        "prioridad": clasificacion.prioridad,
        "linea_base": linea_base,
        "alerta": alerta,
    }


def _enlace(url: str, texto: str) -> str:
    if url.startswith(("https://", "http://")):
        return f'<a href="{html.escape(url, quote=True)}">{html.escape(texto)}</a>'
    return html.escape(texto)


def explicar(fila: dict[str, Any], zona: str = "Europe/Madrid") -> str:
    """Explica en lenguaje claro por qué el robot clasificó así un elemento (traza de CA6.1).

    `fila` es un elemento del almacén (`Almacen.elemento(id)`). Devuelve HTML para Telegram.
    """
    traza = fila.get("traza") or {}
    if isinstance(traza, str):
        try:
            traza = json.loads(traza)
        except json.JSONDecodeError:
            traza = {}
    fuente = traza.get("fuente") or fila.get("fuente", "")
    prioridad = traza.get("prioridad") or fila.get("prioridad", "")
    familia = traza.get("familia") or fila.get("familia", "")
    url = traza.get("url") or fila.get("url") or ""
    publicado = leer_fecha(traza.get("fecha_publicada") or fila.get("fecha"))
    recogido = traza.get("recogido") or fila.get("recogido") or ""

    lineas = [
        f"🔎 <b>¿Por qué?</b> · elemento {html.escape(str(fila.get('id', '?')))}",
        f"<b>{html.escape(fila.get('titulo', ''))}</b>",
        "",
        f"• <b>Fuente:</b> {html.escape(NOMBRE_FUENTE.get(fuente, fuente))}",
    ]
    if url:
        lineas.append(f"• <b>Original:</b> {_enlace(url, 'abrir la página')}")
    if publicado:
        lineas.append(f"• <b>Publicado:</b> {fecha_larga(publicado)}")
    if recogido:
        lineas.append(f"• <b>Recogido:</b> {momento_local(recogido, zona)} (hora local)")
    lineas.append(
        f"• <b>Resultado:</b> {emoji(prioridad)} {html.escape(nombre_prioridad(prioridad))}"
        f" · familia <b>{html.escape(familia)}</b>"
    )

    datos = fila.get("datos")
    cambios = datos.get("cambios") if isinstance(datos, dict) else None
    if cambios:
        lineas += ["", "<b>Cambios de horario detectados:</b>"]
        for c in cambios:
            dia = c.get("etiqueta") or c.get("dia") or c.get("fecha") or ""
            antes = c.get("antes") or "sin horario especial"
            lineas.append(
                f"• {html.escape(str(dia))}: {html.escape(str(c.get('horas', '')))}"
                f" (antes: {html.escape(str(antes))})"
            )

    lineas += ["", "<b>Reglas aplicadas:</b>"]
    reglas = traza.get("reglas") or []
    if reglas:
        lineas += [f"{i}. {html.escape(r)}" for i, r in enumerate(reglas, 1)]
        lineas.append("<i>P = tabla de prioridad: gana la primera regla que se cumple. "
                      "F = tabla de familia: gana la plataforma que el título nombra antes.</i>")
    else:
        lineas.append("— (este elemento no tiene reglas guardadas)")

    if traza.get("linea_base"):
        lineas += ["", "ℹ️ Se guardó como histórico en la primera recogida de su fuente: no generó aviso."]
    elif traza.get("alerta"):
        lineas += ["", "🚨 El robot lo avisó al momento, sin esperar al resumen diario."]
    return "\n".join(lineas)
