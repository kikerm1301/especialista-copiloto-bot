"""Fuente 2 · Versiones de software para desarrolladores (RSS 2.0).

Feed: https://developer.apple.com/news/releases/rss/releases.rss
Cada <item> es una versión publicada: título con la versión y la compilación
(«iOS 27.3 RC (24C65)»), enlace, <guid>, fecha RFC 822 («Mon, 07 Dec 2026 10:00:00 PST»)
y una lista de enlaces («View downloads», «View release notes»).

Este módulo también define las funciones comunes de las dos fuentes RSS
(`parsear_feed`, `fecha_de_entrada`, `texto_plano`, `recortar`); `noticias.py` las reutiliza.
"""
from __future__ import annotations

import io
import logging
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any, Callable
from urllib.parse import urljoin

import feedparser
from bs4 import BeautifulSoup

from .base import Elemento
from .http import ClienteHTTP

log = logging.getLogger(__name__)

URL = "https://developer.apple.com/news/releases/rss/releases.rss"
BASE = "https://developer.apple.com/"


# ----------------------------------------------------------- funciones comunes RSS
def leer_feed(texto: str | bytes) -> list[Any]:
    """Interpreta un feed RSS o Atom y devuelve sus entradas.

    Se pasa como flujo de bytes: así feedparser nunca intenta descargar nada por su
    cuenta (si recibe un texto con forma de URL, lo descargaría sin respetar robots.txt).
    Lanza ValueError si el texto no es un feed con entradas.
    """
    datos = texto.encode("utf-8") if isinstance(texto, str) else texto
    feed = feedparser.parse(io.BytesIO(datos))
    if not feed.entries:
        motivo = feed.get("bozo_exception") or "sin entradas"
        raise ValueError(f"el feed no tiene entradas ({motivo})")
    return list(feed.entries)


def parsear_feed(texto: str | bytes, convertir: Callable[[Any], Elemento], fuente: str) -> list[Elemento]:
    """Convierte cada entrada del feed con `convertir` (orden del feed, sin duplicados).

    Una entrada que no se entiende (ValueError) se registra en el log y se salta.
    Lanza ValueError si no queda ninguna entrada legible.
    """
    elementos: list[Elemento] = []
    vistos: set[str] = set()
    for entrada in leer_feed(texto):
        try:
            e = convertir(entrada)
        except ValueError as exc:
            log.warning("%s: entrada ignorada (%s)", fuente, exc)
            continue
        if e.id_externo not in vistos:   # sin duplicados dentro de una recogida
            vistos.add(e.id_externo)
            elementos.append(e)
    if not elementos:
        raise ValueError(f"el feed de {fuente} no tiene entradas legibles")
    return elementos


def fecha_de_entrada(entrada: Any) -> tuple[str, str]:
    """Fecha publicada de una entrada: («AAAA-MM-DD», instante ISO completo).

    Se respeta la zona horaria que publica la fuente (PST, UTC…): la fecha es la
    que ve un lector del feed. Lanza ValueError si la entrada no tiene fecha.
    """
    for clave in ("published", "updated"):
        texto = (entrada.get(clave) or "").strip()
        if not texto:
            continue
        for convertir in (datetime.fromisoformat, parsedate_to_datetime):   # Atom, RSS
            try:
                momento = convertir(texto)
            except (TypeError, ValueError, IndexError):
                continue
            return momento.date().isoformat(), momento.isoformat()
    for clave in ("published_parsed", "updated_parsed"):   # último recurso: UTC de feedparser
        partes = entrada.get(clave)
        if partes:
            momento = datetime(*partes[:6], tzinfo=timezone.utc)
            return momento.date().isoformat(), momento.isoformat()
    raise ValueError("entrada sin fecha")


def texto_plano(texto: str) -> str:
    """Quita las etiquetas HTML y las entidades, y une los espacios."""
    if "<" in texto or "&" in texto:
        texto = BeautifulSoup(texto, "html.parser").get_text(" ")
    return " ".join(texto.split())


def recortar(texto: str, maximo: int) -> str:
    """Corta el texto a `maximo` caracteres como mucho, con «…» si lo corta."""
    if len(texto) <= maximo:
        return texto
    return texto[: maximo - 1].rstrip() + "…"


# ------------------------------------------------------------------- esta fuente
def _enlaces(entrada: Any) -> list[dict[str, str]]:
    """Enlaces de <content:encoded> («View downloads», «View release notes»…) con URL absoluta."""
    contenido = entrada.get("content") or []
    if not contenido:
        return []
    sopa = BeautifulSoup(contenido[0].get("value", ""), "html.parser")
    return [
        {"texto": " ".join(a.get_text(" ").split()), "url": urljoin(BASE, a["href"])}
        for a in sopa.find_all("a", href=True)
    ]


def _elemento(entrada: Any) -> Elemento:
    titulo = " ".join((entrada.get("title") or "").split())
    url = entrada.get("link") or ""
    id_externo = entrada.get("id") or url
    if not titulo or not id_externo:
        raise ValueError("entrada sin título o sin identificador")
    fecha, instante = fecha_de_entrada(entrada)
    enlaces = _enlaces(entrada)
    detalle = " · ".join(e["texto"] for e in enlaces) or texto_plano(entrada.get("summary") or "")
    return Elemento(
        fuente="versiones",
        id_externo=id_externo,
        titulo=titulo,
        url=url,
        fecha=fecha,
        detalle=recortar(detalle, 300),
        datos={"publicado": instante, "enlaces": enlaces},
    )


def parsear(texto: str | bytes) -> list[Elemento]:
    """Función pura: texto del feed → lista de Elemento (orden del feed, sin duplicados)."""
    return parsear_feed(texto, _elemento, "versiones")


class FuenteVersiones:
    nombre = "versiones"

    def __init__(self, cliente: ClienteHTTP | None = None, url: str = URL) -> None:
        self.cliente = cliente or ClienteHTTP()   # o un doble con la misma API (tests)
        self.url = url

    def recoger(self) -> list[Elemento]:
        # bytes y no texto: feedparser lee la codificación de la cabecera XML del feed
        return parsear(self.cliente.bytes(self.url))
