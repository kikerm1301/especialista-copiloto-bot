"""/cmp: comparar dos modelos en la web de Apple (decisión del ingeniero, 13 dic 2026).

Flujo con botones y sin estado: el `callback_data` lleva la categoría y la posición de
los modelos ya elegidos (`cmp`, `cmp|mac`, `cmp|mac|3`, `cmp|mac|3|7`; máx. 64 bytes).

Fuentes (públicas de Apple, con robots.txt respetado por `ClienteHTTP`):
- Página de comparación `https://www.apple.com/es/<cat>/compare/`: lista de modelos, con
  su nombre en español (bloque `#backport-data`) y su identificador para `?modelList=`
  (`supplement.json`, campo `en`). Es lo mismo que usa la página para leer el enlace.
- Tienda online `https://www.apple.com/es/shop/buy-<cat>`: qué se vende ahora.
  · iPhone: la tienda lista cada modelo (iphone-17, iphone-18-pro…); se aceptan también
    sus variantes de tamaño (-max, -plus).
  · iPad, Mac y Apple Watch: la tienda lista familias (ipad-air, mac-mini…); se usan los
    grupos «… actuales» / «Nuevos …» de la página de comparación, que coinciden con ellas.
  · AirPods: no hay página de compra propia ni grupo «actuales»; se quitan los modelos
    de una «generación» anterior.
- Pantallas: Apple no tiene página de comparación de pantallas; la lista sale de la
  tienda (`buy-mac`, enlaces studio-display*) y el enlace es apple.com/es/displays/.

Las listas se guardan en memoria 12 horas para que los botones respondan rápido.
"""
from __future__ import annotations

import json
from html import escape as esc
import re
import threading
import time
from dataclasses import dataclass
from typing import Any, Callable

from bs4 import BeautifulSoup

BASE = "https://www.apple.com"
URL_PANTALLAS = f"{BASE}/es/displays/"
CADUCIDAD_S = 12 * 3600

# código → (etiqueta del botón, ruta de la página de comparación o None)
CATEGORIAS: dict[str, tuple[str, str | None]] = {
    "iphone": ("📱 iPhone", "iphone"),
    "ipad": ("📱 iPad", "ipad"),
    "mac": ("💻 Mac (MacBook, iMac, Mac mini, Mac Studio)", "mac"),
    "pantallas": ("🖥️ Pantallas", None),
    "watch": ("⌚ Apple Watch", "watch"),
    "airpods": ("🎧 AirPods", "airpods"),
}

Botones = list[list[tuple[str, str]]]


@dataclass(frozen=True)
class Modelo:
    nombre: str        # «MacBook Air de 13″ (M5)»
    clave: str         # «MacBook-Air-M5» (modelList) o slug de tienda en pantallas


@dataclass
class Paso:
    texto: str
    botones: Botones


def url_comparacion(categoria: str) -> str:
    return f"{BASE}/es/{CATEGORIAS[categoria][1]}/compare/"


def url_tienda(categoria: str) -> str:
    ruta = "mac" if categoria == "pantallas" else categoria
    return f"{BASE}/es/shop/buy-{ruta}"


# ------------------------------------------------------------------ análisis de páginas
def modelos_de_comparacion(html: str, suplemento: dict[str, Any]) -> list[tuple[Modelo, list[str]]]:
    """(modelo, grupos a los que pertenece) en el orden de la página de comparación."""
    sopa = BeautifulSoup(html, "lxml")
    bloque = sopa.find(id="backport-data")
    if bloque is None:
        return []
    filas = bloque.select(".backport-row")
    if not filas:
        return []
    celdas = filas[0].select('[data-type="products"]')
    modelos = []
    for c in celdas:
        clave = (suplemento.get(c.get("id"), {}) or {}).get("en")
        if clave:
            modelos.append((Modelo(c.get_text(" ", strip=True).replace("\xa0", " "), clave), []))
    for fila in filas[1:]:
        grupo = fila.find(attrs={"data-type": "features"})
        items = fila.find_all(attrs={"data-type": "featureItems"}, recursive=False)
        if grupo is None or len(items) != len(celdas) or len(celdas) != len(modelos):
            continue
        nombre = grupo.get_text(" ", strip=True)
        for (_, grupos), item in zip(modelos, items):
            if item.get("data-true") == "true":
                grupos.append(nombre)
    return modelos


def slugs_tienda(html: str, categoria: str) -> list[str]:
    """Slugs de los productos que enlaza la tienda: /es/shop/buy-iphone/iphone-17 → iphone-17."""
    ruta = "mac" if categoria == "pantallas" else categoria
    patron = re.compile(rf"/es/shop/buy-{ruta}/([a-z0-9-]+)")
    vistos: list[str] = []
    for m in patron.finditer(html):
        if m.group(1) not in vistos:
            vistos.append(m.group(1))
    return vistos


def _es_grupo_actual(nombre: str) -> bool:
    n = nombre.lower()
    return "actual" in n or n.startswith("nuevos")


def a_la_venta(categoria: str, modelos: list[tuple[Modelo, list[str]]], tienda: list[str]) -> list[Modelo]:
    """Filtra los modelos de la comparación a los que se venden ahora (ver docstring)."""
    if categoria == "iphone":
        en_tienda = set(tienda)
        def vendido(clave: str) -> bool:
            base = re.sub(r"-(max|plus)$", "", clave)
            return clave in en_tienda or base in en_tienda
        elegidos = [m for m, _ in modelos if vendido(m.clave)]
    elif any(_es_grupo_actual(g) for _, grupos in modelos for g in grupos):
        elegidos = [m for m, grupos in modelos if any(_es_grupo_actual(g) for g in grupos)]
    else:                                   # AirPods
        elegidos = [m for m, _ in modelos if "generación" not in m.nombre]
    return elegidos or [m for m, _ in modelos]


def pantallas_de_tienda(html: str) -> list[Modelo]:
    """Studio Display, Studio Display XDR… desde la tienda de Mac."""
    sopa = BeautifulSoup(html, "lxml")
    vistos: dict[str, Modelo] = {}
    for a in sopa.find_all("a", href=True):
        m = re.search(r"/es/shop/buy-mac/((?:studio|pro)-display[a-z0-9-]*)", a["href"])
        if not m or m.group(1) in vistos:
            continue
        nombre = a.get_text(" ", strip=True).replace("\xa0", " ")
        nombre = re.split(r"\s+(Más de cerca|Comprar)\b", nombre)[0].strip() or m.group(1)
        vistos[m.group(1)] = Modelo(nombre, m.group(1))
    return list(vistos.values())


# ------------------------------------------------------------------ catálogo con caché
class Catalogo:
    """Descarga y guarda en memoria la lista de modelos de cada categoría."""

    def __init__(self, cliente: Any = None, reloj: Callable[[], float] = time.monotonic) -> None:
        self._cliente = cliente
        self._reloj = reloj
        self._cache: dict[str, tuple[float, list[Modelo]]] = {}
        self._cerrojo = threading.Lock()

    def _http(self) -> Any:
        if self._cliente is None:
            from .fuentes.http import ClienteHTTP
            self._cliente = ClienteHTTP()
        return self._cliente

    def modelos(self, categoria: str) -> list[Modelo]:
        with self._cerrojo:
            guardado = self._cache.get(categoria)
            if guardado and self._reloj() - guardado[0] < CADUCIDAD_S:
                return guardado[1]
            lista = self._descargar(categoria)
            if lista:
                self._cache[categoria] = (self._reloj(), lista)
            return lista

    def _descargar(self, categoria: str) -> list[Modelo]:
        http = self._http()
        if categoria == "pantallas":
            return pantallas_de_tienda(http.texto(url_tienda(categoria)))
        # AirPods no tiene página de compra propia (buy-airpods da 404): no se descarga.
        tienda = "" if categoria == "airpods" else http.texto(url_tienda(categoria))
        base = url_comparacion(categoria)
        html = http.texto(base)
        suplemento = json.loads(http.texto(base + "supplement.json"))
        modelos = modelos_de_comparacion(html, suplemento)
        return a_la_venta(categoria, modelos, slugs_tienda(tienda, categoria))


CATALOGO = Catalogo()


# ------------------------------------------------------------------ pasos del flujo
def inicio() -> Paso:
    botones = [[(etiqueta, f"cmp|{codigo}")] for codigo, (etiqueta, _) in CATEGORIAS.items()]
    return Paso("🆚 <b>Comparar dos modelos</b>\nPaso 1 de 3: elige el producto.", botones)


def _sin_modelos(categoria: str) -> Paso:
    return Paso(f"⚠️ No pude leer los modelos de {esc(CATEGORIAS[categoria][0])} en la web de Apple. "
                "Inténtalo de nuevo en unos minutos.", [[("↩️ Volver", "cmp")]])


def siguiente(datos: str, catalogo: Catalogo | None = None) -> Paso:
    """Paso del flujo para un `callback_data`. Nunca lanza: si no lo entiende, vuelve al inicio."""
    catalogo = catalogo or CATALOGO
    partes = datos.split("|")
    if len(partes) < 2 or partes[0] != "cmp" or partes[1] not in CATEGORIAS or len(partes) > 4:
        return inicio()
    categoria = partes[1]
    try:
        indices = [int(x) for x in partes[2:]]
    except ValueError:
        return inicio()
    try:
        modelos = catalogo.modelos(categoria)
    except Exception:                    # red caída, robots.txt, HTML cambiado…
        return _sin_modelos(categoria)
    if len(modelos) < 2:
        return _sin_modelos(categoria)
    if any(not 0 <= i < len(modelos) for i in indices) or len(set(indices)) != len(indices):
        return inicio()

    nombre_cat = CATEGORIAS[categoria][0]
    if len(indices) < 2:
        paso = len(indices) + 2
        texto = f"🆚 <b>{esc(nombre_cat)}</b>\nPaso {paso} de 3: elige el {'primer' if not indices else 'segundo'} modelo."
        if indices:
            texto += f"\nPrimer modelo: {esc(modelos[indices[0]].nombre)}"
        prefijo = "|".join(partes)
        botones = [[(m.nombre[:60], f"{prefijo}|{i}")] for i, m in enumerate(modelos) if i not in indices]
        botones.append([("↩️ Volver", "cmp" if not indices else f"cmp|{categoria}")])
        return Paso(texto, botones)

    a, b = (modelos[i] for i in indices)
    if categoria == "pantallas":
        enlace = URL_PANTALLAS
        detalle = (f"Apple no tiene página de comparación de pantallas. Esta página muestra "
                   f"las dos juntas:\n{enlace}\n\n• {a.nombre}: {BASE}/es/shop/buy-mac/{a.clave}"
                   f"\n• {b.nombre}: {BASE}/es/shop/buy-mac/{b.clave}")
    else:
        enlace = f"{url_comparacion(categoria)}?modelList={a.clave},{b.clave}"
        detalle = f"Abre la comparación en la web de Apple:\n{enlace}"
    texto = f"🆚 <b>{esc(a.nombre)}</b> frente a <b>{esc(b.nombre)}</b>\n\n{esc(detalle)}"
    return Paso(texto, [[("🔗 Abrir la comparación", f"url:{enlace}")], [("🔁 Otra comparación", "cmp")]])
