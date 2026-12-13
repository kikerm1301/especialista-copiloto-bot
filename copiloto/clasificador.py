"""Decisión (R2, CA2.1): clasifica cada elemento con reglas condición–acción.

Es un softbot basado en reglas (Tema 4). Las reglas son DATOS (dos tablas), no `if`
dispersos por el código. Cada regla tiene un identificador, una condición escrita en
lenguaje claro, la condición que se evalúa y una acción.

- Tabla de PRIORIDAD (P1–P7): el motor recorre la tabla en orden y aplica la PRIMERA
  regla cuya condición se cumple. La última (P7) es la regla por defecto: todo elemento
  recibe una prioridad.
- Tabla de FAMILIA (F1–F8 + F9 por defecto): cada regla tiene palabras clave. Una palabra
  clave coincide si aparece en el título como palabra completa y escrita como la escribe
  Apple (mayúsculas incluidas: «Watch» sí, «watch» no). Si el título nombra varias
  plataformas, gana la que aparece ANTES en el título (estrategia de resolución de
  conflictos). Si no nombra ninguna, se aplica F9 → Otros.

`clasificar()` devuelve también el texto de las reglas aplicadas: va a la traza (CA6.1), que
guarda por qué el robot decidió cada prioridad y cada familia.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable

from .fuentes.base import Elemento
from .modelo import emoji, nombre_prioridad


@dataclass(frozen=True)
class Clasificacion:
    """Resultado de la decisión para un elemento."""
    familia: str          # una de modelo.FAMILIAS
    prioridad: str        # código de modelo.PRIORIDADES
    reglas: list[str]     # reglas aplicadas, con su id y su explicación (traza, CA6.1)


# ----------------------------------------------------------------- tabla de prioridad
# «beta», «RC» o «Release Candidate» como palabra completa: "iOS 27.3 beta 3", "Xcode 27.3 RC".
_BETA = re.compile(r"\b(beta|RC|Release Candidate)\b", re.IGNORECASE)


def es_beta(titulo: str) -> bool:
    """True si el título anuncia una beta o una RC (Release Candidate)."""
    return _BETA.search(titulo) is not None


# Herramientas para desarrolladores: no afectan a los clientes de la tienda.
# Decisión del ingeniero (13 dic 2026): bajan a ⚪ para no meter ruido en el resumen.
HERRAMIENTAS_DESARROLLO = ("TestFlight", "App Store Connect", "Transporter")
_HERRAMIENTA = re.compile(r"\b(" + "|".join(map(re.escape, HERRAMIENTAS_DESARROLLO)) + r")\b")


def es_herramienta(titulo: str) -> bool:
    """True si el título es de una herramienta para desarrolladores (TestFlight, App Store Connect...)."""
    return _HERRAMIENTA.search(titulo) is not None


@dataclass(frozen=True)
class ReglaPrioridad:
    id: str
    condicion_texto: str                     # la condición, en lenguaje claro
    condicion: Callable[[Elemento], bool]    # la condición que evalúa el robot
    prioridad: str                           # acción: código de prioridad

    def explicar(self) -> str:
        return f"{self.id}: {self.condicion_texto} → {emoji(self.prioridad)} {nombre_prioridad(self.prioridad)}"


REGLAS_PRIORIDAD: tuple[ReglaPrioridad, ...] = (
    ReglaPrioridad("P1", "la fuente es la página de seguridad de Apple",
                   lambda e: e.fuente == "seguridad", "seguridad"),
    ReglaPrioridad("P2", "es un cambio de horario de una tienda",
                   lambda e: e.fuente == "tiendas", "tienda"),
    ReglaPrioridad("P3", "es una versión de una herramienta para desarrolladores (TestFlight, App Store Connect, "
                   "Transporter): no afecta a los clientes de la tienda",
                   lambda e: e.fuente == "versiones" and es_herramienta(e.titulo), "noticia"),
    ReglaPrioridad("P4", "es una versión de Apple Developer y el título dice «beta», «RC» o «Release Candidate»",
                   lambda e: e.fuente == "versiones" and es_beta(e.titulo), "beta"),
    ReglaPrioridad("P5", "es una versión de Apple Developer sin «beta» ni «RC» en el título",
                   lambda e: e.fuente == "versiones", "final"),
    ReglaPrioridad("P6", "es una noticia de Apple Newsroom",
                   lambda e: e.fuente == "noticias", "noticia"),
    ReglaPrioridad("P7", "ninguna regla anterior se cumple (regla por defecto)",
                   lambda e: True, "noticia"),
)


# ------------------------------------------------------------------- tabla de familia
def _patron(palabra: str) -> re.Pattern[str]:
    """Palabra completa y con las mayúsculas exactas: «Mac» no coincide con «macOS» ni con «iMac»."""
    return re.compile(r"(?<!\w)" + re.escape(palabra) + r"(?!\w)")


@dataclass(frozen=True)
class ReglaFamilia:
    id: str
    familia: str
    palabras: tuple[str, ...]     # palabras clave, tal como las escribe Apple

    @property
    def condicion_texto(self) -> str:
        return "el título nombra " + " o ".join(f"«{p}»" for p in self.palabras)

    def primera_coincidencia(self, titulo: str) -> tuple[int, str] | None:
        """(posición, palabra) de la palabra clave que aparece antes en el título, o None."""
        mejor: tuple[int, str] | None = None
        for palabra in self.palabras:
            m = _patron(palabra).search(titulo)
            if m and (mejor is None or m.start() < mejor[0]):
                mejor = (m.start(), palabra)
        return mejor


REGLAS_FAMILIA: tuple[ReglaFamilia, ...] = (
    ReglaFamilia("F1", "iPhone", ("iOS", "iPhone")),
    ReglaFamilia("F2", "iPad", ("iPadOS", "iPad")),
    # «MacBook» e «iMac» hacen falta porque «Mac» solo coincide como palabra completa.
    # «Security Update» es el nombre de los parches de macOS antiguos ("Security Update 2026-001 Catalina").
    ReglaFamilia("F3", "Mac", ("macOS", "Mac", "MacBook", "iMac", "Safari", "Security Update")),
    ReglaFamilia("F4", "Watch", ("watchOS", "Watch")),
    ReglaFamilia("F5", "TV", ("tvOS", "Apple TV")),
    ReglaFamilia("F6", "Vision", ("visionOS", "Vision")),
    ReglaFamilia("F7", "AirPods", ("AirPods",)),
    # HomeView: producto de hogar de Apple que ya aparece en las fuentes ("HomeView Software Version 27.3").
    ReglaFamilia("F8", "Home", ("HomePod", "audioOS", "HomeView", "Home")),
)
ID_FAMILIA_DEFECTO = "F9"
FAMILIA_DEFECTO = "Otros"


def elegir_familia(titulo: str) -> tuple[str, str]:
    """Devuelve (familia, explicación de la regla aplicada).

    Estrategia de resolución de conflictos: si coinciden varias reglas, gana la palabra
    clave que aparece antes en el título ("iOS 27.2 and iPadOS 27.2" → iPhone).
    """
    coincidencias: list[tuple[int, int, ReglaFamilia, str]] = []
    for orden, regla in enumerate(REGLAS_FAMILIA):
        encontrada = regla.primera_coincidencia(titulo)
        if encontrada:
            coincidencias.append((encontrada[0], orden, regla, encontrada[1]))
    if not coincidencias:
        return FAMILIA_DEFECTO, (
            f"{ID_FAMILIA_DEFECTO}: el título no nombra ninguna plataforma de la tabla → familia {FAMILIA_DEFECTO}"
        )
    coincidencias.sort(key=lambda c: (c[0], c[1]))
    _, _, regla, palabra = coincidencias[0]
    texto = f"{regla.id}: el título nombra «{palabra}»"
    otras = [f"«{p}»" for _, _, _, p in coincidencias[1:]]
    if otras:
        texto += " antes que " + ", ".join(otras)
    return regla.familia, f"{texto} → familia {regla.familia}"


# ---------------------------------------------------------------------------- motor
def elegir_prioridad(e: Elemento) -> ReglaPrioridad:
    """Primera regla de la tabla de prioridad cuya condición se cumple."""
    for regla in REGLAS_PRIORIDAD:
        if regla.condicion(e):
            return regla
    raise AssertionError("La tabla de prioridad debe acabar con una regla por defecto")  # pragma: no cover


def clasificar(e: Elemento) -> Clasificacion:
    """Aplica las dos tablas de reglas a un elemento (R2)."""
    regla = elegir_prioridad(e)
    familia, texto_familia = elegir_familia(e.titulo)
    return Clasificacion(familia=familia, prioridad=regla.prioridad, reglas=[regla.explicar(), texto_familia])


def describir_reglas() -> list[str]:
    """Las dos tablas en lenguaje claro (para la memoria, la ayuda o la revisión del ingeniero)."""
    lineas = ["Prioridad (se aplica la primera regla que se cumple):"]
    lineas += [f"  {r.explicar()}" for r in REGLAS_PRIORIDAD]
    lineas.append("Familia (si el título nombra varias plataformas, gana la que aparece antes):")
    lineas += [f"  {r.id}: {r.condicion_texto} → {r.familia}" for r in REGLAS_FAMILIA]
    lineas.append(f"  {ID_FAMILIA_DEFECTO}: el título no nombra ninguna de las anteriores → {FAMILIA_DEFECTO}")
    return lineas
