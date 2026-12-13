"""Fuente 5 · Sesiones de Today at Apple de cada tienda (scraping estático de JSON embebido).

Página: https://www.apple.com/es/today/calendar/<slug>/ (calendario de los próximos 14 días).
La web usa Next.js con «App Router»: los datos no van en `__NEXT_DATA__`, sino en el
flujo RSC (React Server Components), unos trozos de texto que el HTML entrega al navegador
con `self.__next_f.push([1, "…"])`. Unidos, forman líneas «id:JSON». Una de ellas contiene
el objeto con los datos del calendario:
  - schedules: {id_sesion: {courseId, startTime y endTime (ms UTC), storeNum, status…}}
  - courses:   {courseId: {name, shortDescription, urlTitle…}}
  - topics:    [{name: "Fotografía", collId: "photography-audience", scheduleIds: […]}, …]
  - stores:    {storeNum: {slug, timezone: {name: "Europe/Madrid"}…}}
Si Apple vuelve a `__NEXT_DATA__`, el parser busca el mismo objeto allí.

Tema: Apple etiqueta cada sesión con varios temas a la vez (p. ej. «Sesiones diarias»,
«Empresas», «Productos», «Mac»). Se elige uno con una regla explícita: el primero de
PRIORIDAD_TEMAS que tenga la sesión (del más concreto al más general).

URL de cada sesión: la misma que publica Apple en el JSON-LD de la página de la sesión
(comprobado el 12 dic 2026): /es/today/event/<urlTitle>/<id_sesion>/?sn=<storeNum>.
"""
from __future__ import annotations

import json
import logging
import re
from datetime import datetime, tzinfo
from typing import Any, Callable
from urllib.parse import quote
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .base import Elemento
from .http import ClienteHTTP
from .tiendas import URL_LISTA, ZONA, json_next_data, parsear_lista
from .versiones import recortar

log = logging.getLogger(__name__)

URL_CALENDARIO = "https://www.apple.com/es/today/calendar/{slug}/"
URL_SESION = "https://www.apple.com/es/today/event/{curso}/{id}/?sn={tienda}"
MAX_DETALLE = 200

# Temas de Apple (collId, estable e independiente del idioma), del más concreto al más general.
PRIORIDAD_TEMAS = (
    "photography-audience",     # Fotografía
    "video-audience",           # Vídeo
    "music-audience",           # Música
    "coding-apps-audience",     # Programación y apps
    "art-design-audience",      # Arte y diseño
    "accessibility-audience",   # Accesibilidad
    "products-audience",        # Productos
    "business-audience",        # Empresas
    "education-audience",       # Educación
)

_PUSH = re.compile(r'self\.__next_f\.push\(\[1,\s*"((?:[^"\\]|\\.)*)"\]\)')
_SLUG = re.compile(r"[A-Za-z0-9-]+")
_ID = re.compile(r"[A-Za-z0-9_-]+")


def url_calendario(slug: str) -> str:
    """URL del calendario de una tienda. Lanza ValueError si el slug no es seguro para una URL."""
    if not _SLUG.fullmatch(slug or ""):
        raise ValueError(f"slug no válido: {slug!r}")
    return URL_CALENDARIO.format(slug=slug)


def texto_rsc(valor: Any) -> str:
    """Texto de un valor del flujo RSC. «$…» es una referencia interna de React
    («$undefined», «$L4a»): no es texto. «$$…» es un «$» literal escapado."""
    if not isinstance(valor, str):
        return ""
    if valor.startswith("$$"):
        valor = valor[1:]
    elif valor.startswith("$"):
        return ""
    return " ".join(valor.split())


# ------------------------------------------------------- localizar los datos
def flujo_rsc(html: str) -> str:
    """Une los trozos `self.__next_f.push([1, "…"])` del HTML en el texto del flujo RSC."""
    trozos = []
    for m in _PUSH.finditer(html):
        try:
            trozos.append(json.loads(f'"{m.group(1)}"'))   # literal de cadena JS (= JSON)
        except json.JSONDecodeError:
            log.debug("sesiones: trozo RSC ilegible")
    return "".join(trozos)


def _es_calendario(obj: Any) -> bool:
    return isinstance(obj, dict) and isinstance(obj.get("schedules"), dict) and isinstance(obj.get("courses"), dict)


def _buscar(raiz: Any, condicion: Callable[[Any], bool]) -> Any:
    """Recorre un JSON (dicts y listas anidados) y devuelve el primer objeto que cumple `condicion`."""
    pila = [raiz]
    while pila:
        obj = pila.pop()
        if condicion(obj):
            return obj
        if isinstance(obj, dict):
            pila.extend(reversed(list(obj.values())))
        elif isinstance(obj, list):
            pila.extend(reversed(obj))
    return None


def datos_calendario(html: str) -> dict[str, Any]:
    """Objeto con `schedules` y `courses`: primero en el flujo RSC; si no, en `__NEXT_DATA__`.

    Lanza ValueError si no está (la web cambió de formato).
    """
    for linea in flujo_rsc(html).split("\n"):
        _, separador, valor = linea.partition(":")
        if not separador or valor[:1] not in ("[", "{"):
            continue
        try:
            obj = json.loads(valor)
        except json.JSONDecodeError:
            continue
        encontrado = _buscar(obj, _es_calendario)
        if encontrado is not None:
            return encontrado
    siguiente = json_next_data(html)
    encontrado = _buscar(siguiente, _es_calendario) if siguiente else None
    if encontrado is None:
        raise ValueError("el calendario no tiene datos de sesiones (ni flujo RSC ni __NEXT_DATA__)")
    return encontrado


# ------------------------------------------------------------ interpretar los datos
def _zona(*objetos: Any) -> tzinfo:
    """Zona horaria del primer objeto con `timezone.name` válido; si no, Europe/Madrid."""
    for obj in objetos:
        tz = obj.get("timezone") if isinstance(obj, dict) else None
        nombre = texto_rsc(tz.get("name")) if isinstance(tz, dict) else ""
        try:
            if nombre:
                return ZoneInfo(nombre)
        except (ZoneInfoNotFoundError, ValueError):
            continue
    return ZONA


def _tienda(datos: dict[str, Any], slug: str | None) -> tuple[str, str, tzinfo]:
    """(slug, número de tienda «R436», zona horaria) del calendario.

    Lanza ValueError si el calendario es de otra tienda (p. ej., una redirección).
    """
    tiendas = datos.get("stores") if isinstance(datos.get("stores"), dict) else {}
    candidatas = [t for t in tiendas.values() if isinstance(t, dict)]
    ubicacion = datos.get("userLocation") if isinstance(datos.get("userLocation"), dict) else {}
    slugs = {t.get("slug") for t in candidatas if t.get("slug")}
    if slug and slugs and slug not in slugs:
        raise ValueError(f"el calendario de {slug} trae datos de otra tienda ({', '.join(sorted(slugs))})")
    tienda = (next((t for t in candidatas if slug and t.get("slug") == slug), None)   # la pedida
              or tiendas.get(str(ubicacion.get("storeNum")))                         # la de la página
              or (candidatas[0] if len(candidatas) == 1 else {}))
    tienda = tienda if isinstance(tienda, dict) else {}
    slug = slug or texto_rsc(tienda.get("slug"))
    if not _SLUG.fullmatch(slug or ""):
        raise ValueError(f"no se sabe de qué tienda es el calendario (slug {slug!r})")
    numero = texto_rsc(tienda.get("storeNum")) or texto_rsc(ubicacion.get("storeNum"))
    return slug, numero, _zona(tienda, ubicacion)


def _temas_por_sesion(topics: Any) -> dict[str, list[tuple[str, str]]]:
    """id_sesion → [(collId, nombre del tema), …], en el orden en que Apple publica los temas."""
    temas: dict[str, list[tuple[str, str]]] = {}
    for t in topics if isinstance(topics, list) else []:
        if not isinstance(t, dict) or not texto_rsc(t.get("name")):
            continue
        for id_sesion in t.get("scheduleIds") or []:
            temas.setdefault(str(id_sesion), []).append((texto_rsc(t.get("collId")), texto_rsc(t.get("name"))))
    return temas


def elegir_tema(temas: list[tuple[str, str]]) -> str:
    """Regla del tema: el primero de PRIORIDAD_TEMAS que tenga la sesión; si no tiene
    ninguno, el primer tema que publica Apple; sin temas, ""."""
    por_id = dict(temas)
    for coll in PRIORIDAD_TEMAS:
        if coll in por_id:
            return por_id[coll]
    return temas[0][1] if temas else ""


def _instante(ms: Any, local: Any, zona: tzinfo) -> str:
    """Instante ISO con la hora local de la tienda: «2026-12-13T10:30:00+01:00».

    Usa `startTime` (milisegundos UTC); si falta, `displayStartTime` (hora local sin zona).
    """
    if isinstance(ms, str) and ms.isdigit():
        ms = int(ms)
    if isinstance(ms, (int, float)) and not isinstance(ms, bool):
        return datetime.fromtimestamp(ms / 1000, zona).isoformat(timespec="seconds")
    if texto_rsc(local):
        momento = datetime.fromisoformat(texto_rsc(local))   # ValueError si no es una fecha
        return (momento if momento.tzinfo else momento.replace(tzinfo=zona)).isoformat(timespec="seconds")
    return ""


def _elemento(id_sesion: str, s: dict[str, Any], cursos: dict[str, Any], temas: dict[str, list[tuple[str, str]]],
              slug: str, numero: str, zona: tzinfo) -> Elemento:
    if not _ID.fullmatch(id_sesion):
        raise ValueError(f"id de sesión no válido: {id_sesion!r}")
    curso = cursos.get(str(s.get("courseId")))
    curso = curso if isinstance(curso, dict) else {}
    titulo = texto_rsc(curso.get("name")) or texto_rsc(curso.get("title"))
    inicio = _instante(s.get("startTime"), s.get("displayStartTime"), zona)
    if not titulo or not inicio:
        raise ValueError(f"sesión {id_sesion} sin título o sin hora de inicio")
    try:
        fin = _instante(s.get("endTime"), s.get("displayEndTime"), zona)
    except (ValueError, OverflowError, OSError):
        fin = ""   # la hora de fin es opcional en el contrato
    descripcion = texto_rsc(curso.get("shortDescription")) or texto_rsc(curso.get("mediumDescription"))
    curso_url = texto_rsc(curso.get("urlTitle"))
    url = (URL_SESION.format(curso=quote(curso_url, safe=""), id=id_sesion, tienda=quote(numero, safe=""))
           if curso_url and numero else URL_CALENDARIO.format(slug=slug))
    return Elemento(
        fuente="sesiones",
        id_externo=f"{slug}:{id_sesion}",
        titulo=titulo,
        url=url,
        fecha=inicio,
        detalle=recortar(descripcion, MAX_DETALLE),
        datos={"tienda": slug, "inicio": inicio, "fin": fin, "titulo": titulo,
               "descripcion": descripcion, "tema": elegir_tema(temas.get(id_sesion, []))},
    )


def parsear(html: str, slug: str | None = None) -> list[Elemento]:
    """Función pura: HTML del calendario de una tienda → sus sesiones, por hora de inicio.

    `slug`: tienda que se pidió (si falta, se toma de la página). Una sesión que no se
    entiende se registra en el log y se salta. Una tienda sin sesiones devuelve [].
    Lanza ValueError si la página no tiene datos de calendario.
    """
    datos = datos_calendario(html)
    slug, numero, zona = _tienda(datos, slug)
    cursos = datos["courses"]
    temas = _temas_por_sesion(datos.get("topics"))
    elementos: list[Elemento] = []
    vistos: set[str] = set()
    for clave, s in datos["schedules"].items():
        if not isinstance(s, dict):
            continue
        if numero and s.get("storeNum") and s.get("storeNum") != numero:
            continue   # sesión de otra tienda
        try:
            e = _elemento(texto_rsc(s.get("id")) or str(clave), s, cursos, temas, slug, numero, zona)
        except (TypeError, ValueError, OverflowError, OSError) as exc:
            log.warning("sesiones: sesión ignorada en %s (%s)", slug, exc)
            continue
        if e.id_externo not in vistos:
            vistos.add(e.id_externo)
            elementos.append(e)
    return sorted(elementos, key=lambda e: (e.fecha, e.id_externo))


class FuenteSesiones:
    nombre = "sesiones"

    def __init__(self, cliente: ClienteHTTP | None = None, slugs: list[str] | None = None) -> None:
        self.cliente = cliente or ClienteHTTP()   # o un doble con la misma API (tests)
        self.slugs = list(slugs) if slugs is not None else None   # None: todas las de storelist
        self.fallos: dict[str, str] = {}          # slug → motivo, en la última recogida
        self.correctas: list[str] = []            # slugs leídos bien (aunque no tengan sesiones)

    def recoger(self) -> list[Elemento]:
        """Descarga el calendario de cada tienda.

        Si falla una tienda, se registra y se sigue con las demás (CA1.2); si fallan
        todas, lanza RuntimeError.
        """
        slugs = self.slugs
        if slugs is None:
            slugs = [t["slug"] for t in parsear_lista(self.cliente.texto(URL_LISTA))]
        elementos: list[Elemento] = []
        self.fallos, self.correctas = {}, []
        for slug in slugs:
            try:
                elementos.extend(parsear(self.cliente.texto(url_calendario(slug)), slug))
            except Exception as exc:   # red, 404, formato…: esta tienda no tumba las demás
                log.warning("sesiones: falló el calendario de %s (%s: %s)", slug, type(exc).__name__, exc)
                self.fallos[slug] = f"{type(exc).__name__}: {exc}"
            else:
                self.correctas.append(slug)
        if slugs and not self.correctas:
            raise RuntimeError(f"fallaron los calendarios de todas las tiendas: {self.fallos}")
        return elementos
