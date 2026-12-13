"""Fuente 1 · Actualizaciones de seguridad de Apple (scraping estático de una tabla HTML).

Página: https://support.apple.com/en-us/100100 («Apple security releases»).
La tabla tiene una fila por actualización y tres columnas:
  1. Nombre, con enlace al aviso. Algunas filas no tienen enlace y llevan una nota
     («Details coming soon», «This update has no published CVE entries.»).
  2. «Available for»: dispositivos o sistemas a los que se aplica.
  3. «Release date»: fecha en inglés, p. ej. «10 Dec 2026».

Identificador estable: `titulo|fecha`. No se usa la URL porque dos filas pueden
compartir el mismo aviso (p. ej. dos versiones de «iOS 18.7.7 and iPadOS 18.7.7»)
y porque una fila sin enlace lo recibe días después: el id no debe cambiar entonces.
"""
from __future__ import annotations

import logging
import re
from datetime import date
from urllib.parse import urljoin

from bs4 import BeautifulSoup, Tag

from .base import Elemento
from .http import ClienteHTTP

log = logging.getLogger(__name__)

URL = "https://support.apple.com/en-us/100100"

MESES_EN = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}
_DIA_MES_ANIO = re.compile(r"(\d{1,2})\s+([A-Za-z]{3,9})\.?,?\s+(\d{4})")   # 10 Dec 2026
_MES_DIA_ANIO = re.compile(r"([A-Za-z]{3,9})\.?\s+(\d{1,2}),?\s+(\d{4})")   # Dec 10, 2026
_ISO = re.compile(r"(\d{4})-(\d{2})-(\d{2})")


def limpiar(texto: str) -> str:
    """Une los espacios repetidos, saltos de línea y espacios duros en un solo espacio."""
    return " ".join(texto.split())


def fecha_iso(texto: str) -> str:
    """Convierte la fecha de la tabla a ISO: «10 Dec 2026» → «2026-12-10».

    Acepta también «December 10, 2026» y «2026-12-10». Lanza ValueError si no la entiende.
    """
    if m := _DIA_MES_ANIO.search(texto):
        dia, mes, anio = m.group(1), m.group(2), m.group(3)
    elif m := _MES_DIA_ANIO.search(texto):
        mes, dia, anio = m.group(1), m.group(2), m.group(3)
    elif m := _ISO.search(texto):
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3))).isoformat()
    else:
        raise ValueError(f"fecha no reconocida: {texto!r}")
    numero_mes = MESES_EN.get(mes[:3].lower())
    if numero_mes is None:
        raise ValueError(f"mes no reconocido: {texto!r}")
    return date(int(anio), numero_mes, int(dia)).isoformat()


def _tabla(sopa: BeautifulSoup) -> Tag:
    """Devuelve la tabla de actualizaciones: la que tiene la columna «Release date»."""
    tablas = sopa.find_all("table")
    for tabla in tablas:
        cabecera = tabla.find("tr")
        if cabecera and "release date" in cabecera.get_text(" ").lower():
            return tabla
    if tablas:   # la cabecera cambió de texto: usamos la tabla más grande
        return max(tablas, key=lambda t: len(t.find_all("tr")))
    raise ValueError("la página no tiene ninguna tabla")


def _elemento(celdas: list[Tag]) -> Elemento:
    """Convierte las celdas de una fila en un Elemento. Lanza ValueError si la fila no vale."""
    nombre, disponible, publicada = celdas[0], celdas[1], celdas[2]
    nota_tag = nombre.find(class_="note")
    nota = limpiar(nota_tag.get_text(" ")) if nota_tag else ""
    if nota_tag:
        nota_tag.extract()   # la nota no forma parte del nombre
    titulo = limpiar(nombre.get_text(" "))
    if not titulo:
        raise ValueError("fila sin nombre")
    enlace = nombre.find("a", href=True)
    url = urljoin(URL, enlace["href"]) if enlace else ""
    fecha = fecha_iso(limpiar(publicada.get_text(" ")))
    para = limpiar(disponible.get_text(" "))
    return Elemento(
        fuente="seguridad",
        id_externo=f"{titulo}|{fecha}",
        titulo=titulo,
        url=url,
        fecha=fecha,
        detalle=f"Disponible para: {para}",
        datos={"disponible_para": para, "nota": nota},
    )


def parsear(html: str) -> list[Elemento]:
    """Función pura: HTML de la página → una lista de Elemento (orden de la tabla).

    Una fila que no se entiende se registra en el log y se salta.
    Lanza ValueError si no sale ninguna actualización (la página cambió de formato).
    """
    tabla = _tabla(BeautifulSoup(html, "lxml"))
    elementos: list[Elemento] = []
    vistos: set[str] = set()
    for fila in tabla.find_all("tr"):
        celdas = fila.find_all("td")
        if len(celdas) < 3:
            continue   # cabecera (<th>) o fila incompleta
        try:
            e = _elemento(celdas)
        except ValueError as exc:
            log.warning("seguridad: fila ignorada (%s)", exc)
            continue
        if e.id_externo not in vistos:   # sin duplicados dentro de una recogida
            vistos.add(e.id_externo)
            elementos.append(e)
    if not elementos:
        raise ValueError("la tabla de seguridad no tiene filas legibles")
    return elementos


class FuenteSeguridad:
    nombre = "seguridad"

    def __init__(self, cliente: ClienteHTTP | None = None, url: str = URL) -> None:
        self.cliente = cliente or ClienteHTTP()   # o un doble con la misma API (tests)
        self.url = url

    def recoger(self) -> list[Elemento]:
        return parsear(self.cliente.texto(self.url))
