"""Fuente 4 · Tiendas Apple de España: lista, contacto y horario (scraping estático de JSON embebido).

Se leen dos tipos de página, las dos con datos JSON dentro del HTML:

1. Lista: https://www.apple.com/es/retail/storelist/ → JSON `<script id="__NEXT_DATA__">`
   (Next.js): props.pageProps.storeList[i] con locale "es_ES" → state[] (provincia)
   → store[] (id, name, slug, telephone, address{city, address1, address2, postalCode, stateName}).

2. Tienda: https://www.apple.com/es/retail/<slug>/ → el horario aparece dos veces:
   a) JSON-LD de schema.org (`<script type="application/ld+json">`, tipo LocalBusiness):
      openingHoursSpecification (semana tipo) y specialOpeningHoursSpecification
      (días con horario especial: festivos, Nochebuena, domingos de apertura…).
   b) `__NEXT_DATA__`: props.pageProps.storeDetails.hours (hoursData y specialHoursData).
   Se usa (a): es un estándar público que Apple mantiene para los buscadores. (b) es la
   estructura interna de la web y puede cambiar en cualquier despliegue; solo se usa si
   falta (a). El 12 dic 2026 las dos daban el mismo horario en las 12 tiendas.

Horario (contrato): lista ordenada y determinista, para comparar entre recogidas (CA1b.1).
Primero la semana tipo (lunes → domingo) y después los días especiales, por fecha:
    [{"dia": "lunes", "fecha": None, "horas": "10:00–22:00", "especial": False}, …,
     {"dia": "24 dic", "fecha": "2026-12-24", "horas": "10:00–18:00", "especial": True}, …]
"""
from __future__ import annotations

import json
import logging
import re
from collections import defaultdict
from datetime import date, datetime, timedelta
from typing import Any, Mapping
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup

from .base import Elemento
from .http import ClienteHTTP

log = logging.getLogger(__name__)

URL_LISTA = "https://www.apple.com/es/retail/storelist/"
URL_TIENDA = "https://www.apple.com/es/retail/{slug}/"
LOCALE = "es_ES"
ZONA = ZoneInfo("Europe/Madrid")

DIAS = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")
DIAS_EN = {d: i for i, d in enumerate(("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"))}
MESES = ("ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sept", "oct", "nov", "dic")
CERRADO = "Cerrado"
MAX_DIAS_RANGO = 92        # un día especial «desde … hasta …» no se expande más allá de 3 meses
_SLUG = re.compile(r"[A-Za-z0-9-]+")
_HORA = re.compile(r"(\d{1,2}):(\d{2})")


# --------------------------------------------------------------- utilidades comunes
def limpio(valor: Any) -> str:
    """Texto limpio: une espacios, saltos de línea y espacios duros. None → ""."""
    return " ".join(str(valor).split()) if valor is not None else ""


def como_lista(valor: Any) -> list[dict[str, Any]]:
    """Devuelve los diccionarios de `valor` (un dict suelto o una lista). Ignora lo demás."""
    valores = valor if isinstance(valor, list) else [valor]
    return [v for v in valores if isinstance(v, dict)]


def url_tienda(slug: str) -> str:
    """URL de la página de una tienda. Lanza ValueError si el slug no es seguro para una URL."""
    if not _SLUG.fullmatch(slug or ""):
        raise ValueError(f"slug no válido: {slug!r}")
    return URL_TIENDA.format(slug=slug)


def hoy() -> date:
    """Fecha de hoy en España (las tiendas publican su horario en hora local)."""
    return datetime.now(ZONA).date()


def json_next_data(html: str | BeautifulSoup) -> dict[str, Any] | None:
    """JSON de `<script id="__NEXT_DATA__">` (páginas Next.js), o None si no está."""
    sopa = html if isinstance(html, BeautifulSoup) else BeautifulSoup(html, "lxml")
    script = sopa.find("script", id="__NEXT_DATA__")
    if script is None or not script.string:
        return None
    try:
        datos = json.loads(script.string)
    except json.JSONDecodeError:
        return None
    return datos if isinstance(datos, dict) else None


def json_ld(sopa: BeautifulSoup) -> list[dict[str, Any]]:
    """Objetos JSON-LD (schema.org) de la página, incluidos los de un `@graph`."""
    objetos: list[dict[str, Any]] = []
    for script in sopa.find_all("script", type="application/ld+json"):
        try:
            dato = json.loads(script.string or "")
        except json.JSONDecodeError:
            continue
        for obj in como_lista(dato):
            objetos.append(obj)
            objetos.extend(como_lista(obj.get("@graph")))
    return objetos


# ------------------------------------------------------------- lista de tiendas
def _tienda(s: dict[str, Any], provincia: str) -> dict[str, str]:
    slug = limpio(s["slug"])
    url = url_tienda(slug)   # valida el slug: luego forma parte de URLs
    d = s.get("address") if isinstance(s.get("address"), dict) else {}
    ciudad = limpio(d.get("city"))
    partes = (limpio(d.get("address1")), limpio(d.get("address2")), limpio(f"{d.get('postalCode') or ''} {ciudad}"))
    return {
        "slug": slug,
        "nombre": limpio(s.get("name")) or slug,
        "ciudad": ciudad,
        "provincia": limpio(d.get("stateName")) or provincia,
        "telefono": limpio(s.get("telephone")),
        "direccion": ", ".join(p for p in partes if p),
        "url": url,
    }


def parsear_lista(html: str, locale: str = LOCALE) -> list[dict[str, str]]:
    """Función pura: HTML de storelist → tiendas del país (sin horario), en el orden de la web.

    Cada tienda es un dict con slug, nombre, ciudad, provincia, telefono, direccion y url.
    Lanza ValueError si la página no tiene la lista del país.
    """
    datos = json_next_data(html)
    if datos is None:
        raise ValueError("storelist sin JSON __NEXT_DATA__")
    paises = ((datos.get("props") or {}).get("pageProps") or {}).get("storeList")
    pais = next((p for p in como_lista(paises) if p.get("locale") == locale), None)
    if pais is None:
        raise ValueError(f"storelist sin tiendas de {locale}")
    # España agrupa las tiendas por provincia (state); otros países las ponen sueltas.
    grupos = como_lista(pais.get("state")) or [{"name": "", "store": pais.get("store")}]
    tiendas: list[dict[str, str]] = []
    vistos: set[str] = set()
    for grupo in grupos:
        for s in como_lista(grupo.get("store")):
            try:
                t = _tienda(s, limpio(grupo.get("name")))
            except (KeyError, ValueError) as exc:
                log.warning("tiendas: tienda ignorada en la lista (%s)", exc)
                continue
            if t["slug"] not in vistos:
                vistos.add(t["slug"])
                tiendas.append(t)
    if not tiendas:
        raise ValueError(f"storelist sin tiendas legibles de {locale}")
    return tiendas


# ----------------------------------------------------------------------- horario
def _hora(valor: Any) -> str | None:
    """«10:00:00» → «10:00»; «9:30» → «09:30»; otra cosa → None."""
    m = _HORA.search(limpio(valor))
    return f"{int(m.group(1)):02d}:{m.group(2)}" if m else None


def horas_texto(abre: Any, cierra: Any, cerrado: bool = False) -> str:
    """Franja horaria «10:00–22:00», o «Cerrado» si no hay horas (o son 00:00–00:00)."""
    a, c = _hora(abre), _hora(cierra)
    if cerrado or not a or not c or a == c == "00:00":
        return CERRADO
    return f"{a}–{c}"


def _unir(franjas: list[str]) -> str:
    """Une las franjas de un mismo día («10:00–14:00, 17:00–21:00»). Sin franjas → «Cerrado»."""
    abiertas = sorted({f for f in franjas if f != CERRADO})
    return ", ".join(abiertas) if abiertas else CERRADO


def _dias_semana(valor: Any) -> list[int]:
    """«Sunday» o «https://schema.org/Sunday» (o una lista de ellos) → [6]."""
    valores = valor if isinstance(valor, list) else [valor]
    nombres = (limpio(v).rstrip("/").rsplit("/", 1)[-1].lower() for v in valores)
    return [DIAS_EN[n] for n in nombres if n in DIAS_EN]


def _fechas(desde: Any, hasta: Any, dias: list[int]) -> list[str]:
    """Fechas ISO de un día especial (validFrom → validThrough). Lanza ValueError si no son fechas."""
    inicio = date.fromisoformat(limpio(desde)[:10])
    fin = date.fromisoformat(limpio(hasta or desde)[:10])
    n = (fin - inicio).days
    if n < 0 or n > MAX_DIAS_RANGO:
        n = 0
    fechas = [inicio + timedelta(days=i) for i in range(n + 1)]
    if n and dias:   # en un rango, solo los días de la semana indicados
        fechas = [f for f in fechas if f.weekday() in dias]
    return [f.isoformat() for f in fechas]


Leido = tuple[dict[int, list[str]], dict[str, list[str]]]   # (semana tipo, días especiales)


def _horario_ld(sopa: BeautifulSoup) -> Leido | None:
    """Horario del JSON-LD de schema.org (fuente principal)."""
    negocio = next((o for o in json_ld(sopa) if "openingHoursSpecification" in o), None)
    if negocio is None:
        return None
    semana: dict[int, list[str]] = defaultdict(list)
    for spec in como_lista(negocio.get("openingHoursSpecification")):
        for dia in _dias_semana(spec.get("dayOfWeek")):
            semana[dia].append(horas_texto(spec.get("opens"), spec.get("closes")))
    especiales: dict[str, list[str]] = defaultdict(list)
    for spec in como_lista(negocio.get("specialOpeningHoursSpecification")):
        try:
            fechas = _fechas(spec.get("validFrom"), spec.get("validThrough"), _dias_semana(spec.get("dayOfWeek")))
        except ValueError as exc:
            log.warning("tiendas: día especial ignorado (%s)", exc)
            continue
        for f in fechas:
            especiales[f].append(horas_texto(spec.get("opens"), spec.get("closes")))
    return semana, especiales


def _horario_next(sopa: BeautifulSoup) -> Leido | None:
    """Horario del JSON interno de Next.js (respaldo)."""
    try:
        horas = json_next_data(sopa)["props"]["pageProps"]["storeDetails"]["hours"]
    except (KeyError, TypeError):
        return None
    semana: dict[int, list[str]] = defaultdict(list)
    for d in como_lista(horas.get("hoursData")):
        dia = DIAS_EN.get(limpio(d.get("name")).lower())
        if dia is not None:
            semana[dia].append(horas_texto(d.get("openTime"), d.get("closeTime"), bool(d.get("closed"))))
    especiales: dict[str, list[str]] = defaultdict(list)
    for d in como_lista(horas.get("specialHoursData")):
        try:
            f = date.fromisoformat(limpio(d.get("date"))[:10]).isoformat()
        except ValueError as exc:
            log.warning("tiendas: día especial ignorado (%s)", exc)
            continue
        especiales[f].append(horas_texto(d.get("openTime"), d.get("closeTime"), bool(d.get("closed"))))
    return semana, especiales


def _lista_horario(leido: Leido, desde: date | None) -> list[dict[str, Any]]:
    """Construye la lista del contrato: semana tipo (lunes → domingo) + especiales por fecha."""
    semana, especiales = leido
    horario: list[dict[str, Any]] = [
        {"dia": DIAS[i], "fecha": None, "horas": _unir(semana.get(i, [])), "especial": False}
        for i in range(7)
    ]
    for f in sorted(especiales):
        if desde is not None and f < desde.isoformat():
            continue   # día especial ya pasado
        d = date.fromisoformat(f)
        horario.append({"dia": f"{d.day} {MESES[d.month - 1]}", "fecha": f,
                        "horas": _unir(especiales[f]), "especial": True})
    return horario


def parsear_horario(html: str, desde: date | None = None) -> list[dict[str, Any]]:
    """Función pura: HTML de la página de una tienda → horario (lista del contrato).

    `desde`: si se indica, quita los días especiales anteriores a esa fecha.
    Lanza ValueError si la página no tiene horario legible.
    """
    sopa = BeautifulSoup(html, "lxml")
    for extraer in (_horario_ld, _horario_next):   # primero el estándar; si falta, el respaldo
        try:
            leido = extraer(sopa)
        except (AttributeError, KeyError, TypeError, ValueError) as exc:
            log.warning("tiendas: %s ilegible (%s)", extraer.__name__, exc)
            continue
        if leido and leido[0]:   # hace falta, al menos, la semana tipo
            return _lista_horario(leido, desde)
    raise ValueError("la página de la tienda no tiene horario (ni JSON-LD ni __NEXT_DATA__)")


# ------------------------------------------------------------------- elementos
def elemento_tienda(tienda: Mapping[str, str], horario: list[dict[str, Any]]) -> Elemento:
    """Elemento del contrato. `datos` lleva solo las claves del contrato (las del almacén)."""
    datos: dict[str, Any] = {k: tienda[k] for k in ("slug", "nombre", "ciudad", "provincia", "telefono", "direccion")}
    datos["horario"] = horario
    return Elemento(
        fuente="tiendas",
        id_externo=tienda["slug"],
        titulo=tienda["nombre"],
        url=tienda["url"],
        detalle=" · ".join(p for p in (tienda["direccion"], tienda["telefono"]) if p),
        datos=datos,
    )


def parsear(texto_lista: str, paginas: Mapping[str, str] | None = None, desde: date | None = None) -> list[Elemento]:
    """Función pura: storelist + páginas de tienda ya descargadas → un Elemento por tienda.

    `paginas` asocia slug → HTML de la tienda. Una tienda sin página o sin horario legible
    queda fuera (se registra en el log). Sin `paginas`, solo se lee la lista: el horario
    queda vacío (no usar así en una recogida: un horario vacío parecería un cambio).
    """
    elementos: list[Elemento] = []
    for t in parsear_lista(texto_lista):
        if paginas is None:
            elementos.append(elemento_tienda(t, []))
            continue
        html = paginas.get(t["slug"])
        if html is None:
            continue
        try:
            horario = parsear_horario(html, desde)
        except ValueError as exc:
            log.warning("tiendas: %s sin horario (%s)", t["slug"], exc)
            continue
        elementos.append(elemento_tienda(t, horario))
    return elementos


class FuenteTiendas:
    nombre = "tiendas"

    def __init__(self, cliente: ClienteHTTP | None = None, url_lista: str = URL_LISTA) -> None:
        self.cliente = cliente or ClienteHTTP()   # o un doble con la misma API (tests)
        self.url_lista = url_lista
        self.fallos: dict[str, str] = {}          # slug → motivo, en la última recogida

    def recoger(self) -> list[Elemento]:
        """Descarga la lista y la página de cada tienda.

        Si falla la lista, falla la fuente. Si falla una tienda, se registra y se sigue
        con las demás (CA1.2); si fallan todas, lanza RuntimeError.
        """
        texto_lista = self.cliente.texto(self.url_lista)
        paginas: dict[str, str] = {}
        self.fallos = {}
        for t in parsear_lista(texto_lista):
            try:
                paginas[t["slug"]] = self.cliente.texto(t["url"])
            except Exception as exc:   # red, 404, robots.txt…: esta tienda no tumba las demás
                log.warning("tiendas: no se pudo descargar %s (%s: %s)", t["slug"], type(exc).__name__, exc)
                self.fallos[t["slug"]] = f"{type(exc).__name__}: {exc}"
        elementos = parsear(texto_lista, paginas, desde=hoy())
        for slug in paginas.keys() - {e.id_externo for e in elementos}:
            self.fallos[slug] = "la página no tiene un horario legible"
        if not elementos:
            raise RuntimeError(f"fallaron todas las tiendas: {self.fallos}")
        return elementos
