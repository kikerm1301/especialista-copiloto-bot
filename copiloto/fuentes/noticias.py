"""Fuente 3 · Noticias oficiales de Apple Newsroom (feed Atom).

Feed: https://www.apple.com/newsroom/rss-feed.rss (aunque termina en .rss, es Atom).
Cada <entry> tiene <id> (la URL de la noticia), título, enlace, fecha <updated> en ISO
(UTC), una categoría («PRESS RELEASE», «UPDATE»…), un resumen de una frase y una imagen.
Reutiliza las funciones RSS comunes de `versiones.py`.
"""
from __future__ import annotations

from typing import Any

from .base import Elemento
from .http import ClienteHTTP
from .versiones import fecha_de_entrada, parsear_feed, recortar, texto_plano

URL = "https://www.apple.com/newsroom/rss-feed.rss"
MAX_DETALLE = 300


def _elemento(entrada: Any) -> Elemento:
    titulo = texto_plano(entrada.get("title") or "")
    url = entrada.get("link") or ""
    id_externo = entrada.get("id") or url
    if not titulo or not id_externo:
        raise ValueError("entrada sin título o sin identificador")
    fecha, instante = fecha_de_entrada(entrada)
    resumen = texto_plano(entrada.get("summary") or "")
    etiquetas = entrada.get("tags") or []
    imagen = next((l.get("href", "") for l in entrada.get("links", []) if l.get("rel") == "enclosure"), "")
    return Elemento(
        fuente="noticias",
        id_externo=id_externo,
        titulo=titulo,
        url=url,
        fecha=fecha,
        detalle=recortar(resumen, MAX_DETALLE),
        datos={
            "publicado": instante,
            "categoria": (etiquetas[0].get("term") or "") if etiquetas else "",
            "imagen": imagen,
        },
    )


def parsear(texto: str | bytes) -> list[Elemento]:
    """Función pura: texto del feed → lista de Elemento (orden del feed, sin duplicados)."""
    return parsear_feed(texto, _elemento, "noticias")


class FuenteNoticias:
    nombre = "noticias"

    def __init__(self, cliente: ClienteHTTP | None = None, url: str = URL) -> None:
        self.cliente = cliente or ClienteHTTP()   # o un doble con la misma API (tests)
        self.url = url

    def recoger(self) -> list[Elemento]:
        return parsear(self.cliente.bytes(self.url))
