"""Vocabulario común del robot: familias y prioridades (SPEC R2, CA2.1).

Todos los módulos usan estos códigos. No escribas los literales en otro sitio.
"""
from __future__ import annotations

# Familias de producto (CA2.1), en el orden en que se muestran.
FAMILIAS: tuple[str, ...] = ("iPhone", "iPad", "Mac", "Watch", "TV", "Vision", "AirPods", "Home", "Otros")

# Prioridades: código interno -> (emoji, nombre, orden de aparición en el resumen).
# El orden 0 sale primero. Las alertas de tienda (🏬) van justo después de seguridad:
# un cambio de horario afecta al trabajo del día en tienda.
PRIORIDADES: dict[str, tuple[str, str, int]] = {
    "seguridad": ("🔴", "Seguridad", 0),
    "tienda": ("🏬", "Tiendas", 1),
    "final": ("🟠", "Versión final", 2),
    "beta": ("🟡", "Beta / RC", 3),
    "noticia": ("⚪", "Noticia", 4),
}


# Qué significa cada color, en lenguaje de tienda (decisión del ingeniero, 13 dic 2026:
# los iconos de colores siempre van con un texto que los explica).
SIGNIFICADO: dict[str, str] = {
    "seguridad": "corrige fallos de seguridad: recomienda actualizar",
    "tienda": "cambio de horario en una tienda",
    "final": "versión nueva disponible para los clientes",
    "beta": "versión de prueba para desarrolladores, no para clientes",
    "noticia": "información general",
}


def etiqueta(prioridad: str) -> str:
    """Emoji y nombre juntos, p. ej. '🔴 Seguridad'."""
    return f"{emoji(prioridad)} {nombre_prioridad(prioridad)}"


def leyenda() -> str:
    """Una línea por color: '🔴 Seguridad: corrige fallos de seguridad…'."""
    return "\n".join(f"{etiqueta(p)}: {SIGNIFICADO[p]}" for p in PRIORIDADES)


def emoji(prioridad: str) -> str:
    """Emoji de una prioridad. Devuelve '•' si el código no existe."""
    return PRIORIDADES.get(prioridad, ("•", prioridad, 99))[0]


def nombre_prioridad(prioridad: str) -> str:
    return PRIORIDADES.get(prioridad, ("•", prioridad, 99))[1]


def orden(prioridad: str) -> int:
    return PRIORIDADES.get(prioridad, ("•", prioridad, 99))[2]
