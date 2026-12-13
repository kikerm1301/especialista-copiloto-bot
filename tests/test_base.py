"""Tests de la base común: cliente HTTP educado, almacén y trazabilidad SPEC ↔ tests."""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from copiloto.almacen import Almacen
from copiloto.fuentes.base import Elemento
from copiloto.fuentes.http import BloqueadoPorRobots, ClienteHTTP
from tests.conftest import CRITERIOS
from tests.falsos import RespuestaFalsa

ROBOTS = "User-agent: *\nDisallow: /privado/\n"


class SesionFalsa:
    def __init__(self, paginas: dict[str, str]):
        self.headers: dict[str, str] = {}
        self.paginas = paginas
        self.pedidas: list[str] = []

    def get(self, url, timeout=None):
        self.pedidas.append(url)
        if url in self.paginas:
            return RespuestaFalsa(url, self.paginas[url])
        return RespuestaFalsa(url, "", 404)


class Reloj:
    def __init__(self):
        self.t = 100.0
        self.esperas: list[float] = []

    def __call__(self) -> float:
        return self.t

    def dormir(self, s: float) -> None:
        self.esperas.append(s)
        self.t += s


def _cliente(paginas):
    reloj = Reloj()
    sesion = SesionFalsa(paginas)
    return ClienteHTTP(sesion=sesion, reloj=reloj, dormir=reloj.dormir), sesion, reloj


@pytest.mark.ca("CA1.3")
def test_respeta_robots_txt():
    cliente, sesion, _ = _cliente({
        "https://web.test/robots.txt": ROBOTS,
        "https://web.test/publico/a": "ok",
    })
    assert cliente.texto("https://web.test/publico/a") == "ok"
    with pytest.raises(BloqueadoPorRobots):
        cliente.texto("https://web.test/privado/b")
    assert "https://web.test/privado/b" not in sesion.pedidas, "no debe descargar una URL prohibida"


@pytest.mark.ca("CA1.3")
def test_espera_al_menos_un_segundo_por_web():
    cliente, sesion, reloj = _cliente({
        "https://web.test/robots.txt": ROBOTS,
        "https://web.test/1": "uno",
        "https://web.test/2": "dos",
        "https://otra.test/robots.txt": "",
        "https://otra.test/x": "x",
    })
    momentos: list[float] = []
    original = sesion.get

    def get_con_momento(url, timeout=None):
        momentos.append((url, reloj.t))
        return original(url, timeout)

    sesion.get = get_con_momento
    cliente.texto("https://web.test/1")
    cliente.texto("https://web.test/2")
    cliente.texto("https://otra.test/x")
    por_host: dict[str, list[float]] = {}
    for url, t in momentos:
        por_host.setdefault(url.split("/")[2], []).append(t)
    for host, ts in por_host.items():
        for a, b in zip(ts, ts[1:]):
            assert b - a >= 1.0 - 1e-9, f"{host}: solo {b - a:.2f} s entre peticiones"


@pytest.mark.ca("CA1.1")
def test_almacen_no_duplica():
    a = Almacen(":memory:")
    e = Elemento(fuente="noticias", id_externo="n1", titulo="Una noticia")
    assert a.guardar_elemento(e, "Otros", "noticia", {}) is not None
    assert a.guardar_elemento(e, "Otros", "noticia", {}) is None
    assert a.contar_elementos() == {"noticias": 1}


def test_almacen_tiendas_devuelve_horario_anterior():
    a = Almacen(":memory:")
    h1 = [{"dia": "lunes", "fecha": None, "horas": "10:00–22:00", "especial": False}]
    h2 = [{"dia": "lunes", "fecha": None, "horas": "10:00–21:00", "especial": False}]
    assert a.guardar_tienda("parquesur", "Parquesur", h1, provincia="Madrid") is None
    assert a.guardar_tienda("parquesur", "Parquesur", h2, provincia="Madrid") == h1
    assert a.tienda("parquesur")["horario"] == h2


def test_almacen_contadores_anonimos():
    a = Almacen(":memory:")
    a.incrementar("cita", "parquesur")
    a.incrementar("cita", "parquesur")
    a.incrementar("cita", "xanadu")
    assert a.contadores("cita") == {"parquesur": 2, "xanadu": 1}


@pytest.mark.ca("CA8.1")
def test_tabla_de_criterios_sincronizada_con_spec():
    """Cada criterio obligatorio de SPEC.md aparece en la tabla de make check, y al revés."""
    raiz = Path(__file__).resolve().parents[1]
    # En el proyecto, SPEC.md está en la carpeta superior; en el .zip, en docs/SPEC.md.
    spec = next((p for p in (raiz.parent / "SPEC.md", raiz / "docs" / "SPEC.md") if p.exists()), None)
    if spec is None:
        pytest.skip("No se encuentra SPEC.md")
    texto = spec.read_text(encoding="utf-8")
    # Solo R1–R8: R9 y R10 son trabajo futuro (ADR-016).
    texto = texto.split("### R9.")[0]
    en_spec = set(re.findall(r"\*\*(CA\d+[a-z]?\.\d+):\*\*", texto))
    assert en_spec == set(CRITERIOS), f"Desajuste: {sorted(en_spec ^ set(CRITERIOS))}"
