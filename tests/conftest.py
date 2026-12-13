"""Configuración común de los tests y tabla criterio → resultado (CA8.1).

Cada test declara qué criterios de SPEC.md cubre con `@pytest.mark.ca("CA1.1", ...)`.
`make check` (pytest --tabla) imprime la tabla y la guarda en `datos/ultimo-check.md`.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
FIXTURES = Path(__file__).resolve().parent / "fixtures"

# Criterios de SPEC.md v1.2 (obligatorios + R5). R9 y R10 son trabajo futuro (ADR-016).
CRITERIOS: dict[str, str] = {
    "CA1.1": "Guarda los elementos nuevos en SQLite sin duplicados",
    "CA1.2": "Si una fuente falla, registra el error y sigue con las demás",
    "CA1.3": "Respeta robots.txt y espera ≥ 1 s entre peticiones a la misma web",
    "CA1.4": "Recogida periódica (60 min, configurable en .env)",
    "CA1b.1": "Alerta 🏬 cuando cambia el horario de una tienda",
    "CA1b.2": "/tienda muestra el horario y las próximas sesiones (o las de un día)",
    "CA1b.3": "Filtro de tiendas: Madrid o toda España",
    "CA1b.4": "Botón de /tienda: sesiones de Today at Apple (14 días)",
    "CA1b.5": "Estadísticas de sesiones por tienda y por tema",
    "CA1c.1": "/cita: QR a la web de soporte + pasos + horario en < 3 s",
    "CA1c.2": "El QR abre una web; no exige app ni versión de iOS",
    "CA1c.3": "Tienda inexistente → lista de tiendas válidas",
    "CA1c.4": "La guía de cita no pide ni guarda datos del cliente",
    "CA1c.5": "make estadisticas cuenta las guías de cita por tienda",
    "CA1c.6": "Primero ofrece la llamada al 900 812 703",
    "CA1d.1": "Cada combinación AppleCare+/dispositivo/síntoma → un resultado",
    "CA1d.2": "El resultado 🟢 dice 'posible' y muestra las condiciones",
    "CA1d.3": "Botón ¿Por qué? muestra la regla aplicada y su fuente",
    "CA1d.4": "AppleCare+: solo contadores por tipo, sin datos del cliente",
    "CA2.1": "Cada elemento recibe familia y prioridad",
    "CA2.2": "≥ 18/20 aciertos con el etiquetado del ingeniero",
    "CA3.1": "Resumen diario único, ordenado por prioridad",
    "CA3.2": "Sin novedades: 'Sin cambios' o nada, según .env",
    "CA4.1": "Los comandos responden en < 3 s con datos locales",
    "CA4.2": "Comando desconocido → ayuda, sin error",
    "CA4.3": "Cada color va con su nombre y su significado",
    "CA4.4": "/cmp: producto → 2 modelos → enlace de comparación de Apple",
    "CA5.1": "Gráfica de seguridad por plataforma y mes (12 meses)",
    "CA5.2": "Tiempo medio entre versiones de iOS",
    "CA6.1": "Cada alerta guarda su traza",
    "CA7.1": "El token solo está en .env (fuera de Git y del .zip)",
    "CA7.2": "Solo responde a los chats autorizados",
    "CA8.1": "make check muestra la tabla criterio → resultado",
    "CA8.2": "make zip genera la entrega sin .env ni datos",
    "CA8.3": "Guion de la demo en directo",
}
MANUALES: dict[str, str] = {
    "CA8.3": "se comprueba en la defensa (guion en memoria/guion-demo.md)",
}

_resultados: dict[str, list[str]] = defaultdict(list)


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption("--red", action="store_true", help="ejecuta también los tests que usan internet")
    parser.addoption("--tabla", action="store_true", help="muestra la tabla criterio → resultado (CA8.1)")


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line("markers", "ca(*ids): criterios de aceptación de SPEC.md que cubre el test")
    config.addinivalue_line("markers", "red: usa internet; solo se ejecuta con --red")


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    if config.getoption("--red"):
        return
    saltar = pytest.mark.skip(reason="usa internet (actívalo con --red)")
    for item in items:
        if "red" in item.keywords:
            item.add_marker(saltar)


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(item: pytest.Item, call: pytest.CallInfo):
    informe = yield
    marca = item.get_closest_marker("ca")
    if marca is not None:
        cuenta = informe.when == "call" or (informe.when == "setup" and informe.outcome != "passed")
        if cuenta:
            for ca in marca.args:
                _resultados[ca].append(informe.outcome)
    return informe


def estado_de(ca: str) -> str:
    res = _resultados.get(ca, [])
    if ca in MANUALES and not res:
        return "🖐 manual"
    if not res:
        return "⚪ sin test"
    if "failed" in res:
        return "❌"
    if "passed" in res:
        return "✅"
    return "⏳ pendiente"


def pytest_terminal_summary(terminalreporter, exitstatus, config: pytest.Config) -> None:
    if not config.getoption("--tabla"):
        return
    tr = terminalreporter
    tr.section("Criterios de aceptación · SPEC.md v1.2")
    filas = []
    for ca, desc in CRITERIOS.items():
        estado = estado_de(ca)
        nota = MANUALES.get(ca, "")
        filas.append((ca, estado, desc, nota))
        tr.write_line(f"  {ca:<7} {estado:<13} {desc}" + (f"  ({nota})" if nota else ""))
    total = {e: sum(1 for f in filas if f[1].startswith(e)) for e in ("✅", "❌", "⏳", "🖐", "⚪")}
    tr.write_line("")
    tr.write_line(
        f"  ✅ {total['✅']} cumplidos · ❌ {total['❌']} fallan · ⏳ {total['⏳']} pendientes · "
        f"🖐 {total['🖐']} manuales · ⚪ {total['⚪']} sin test"
    )
    try:
        destino = RAIZ / "datos" / "ultimo-check.md"
        destino.parent.mkdir(exist_ok=True)
        lineas = [
            f"# Último `make check` · {datetime.now():%Y-%m-%d %H:%M}",
            "",
            "| Criterio | Resultado | Descripción |",
            "|---|---|---|",
            *[f"| {ca} | {estado} | {desc}{' — ' + nota if nota else ''} |" for ca, estado, desc, nota in filas],
            "",
        ]
        destino.write_text("\n".join(lineas), encoding="utf-8")
        tr.write_line(f"  Tabla guardada en {destino.relative_to(RAIZ)}")
    except OSError:
        pass


# ----------------------------------------------------------------------------- fixtures
@pytest.fixture
def almacen():
    from copiloto.almacen import Almacen

    a = Almacen(":memory:")
    yield a
    a.cerrar()


@pytest.fixture
def leer_fixture():
    """Devuelve el texto de un archivo de tests/fixtures/."""
    def _leer(nombre: str) -> str:
        return (FIXTURES / nombre).read_text(encoding="utf-8")
    return _leer
