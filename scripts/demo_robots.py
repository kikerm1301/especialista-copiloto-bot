"""Demostración de CA1.3 para la defensa: `make robots`.

Descarga el robots.txt real de www.apple.com con el mismo `ClienteHTTP` que usa el
robot y muestra, para cada URL, la decisión y la regla que la decide. Sin internet,
usa la copia guardada en `tests/fixtures/robots_apple.txt` y lo indica.
"""
from __future__ import annotations

import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from copiloto.fuentes.http import ClienteHTTP  # noqa: E402
from copiloto.fuentes.robots import ReglasRobots  # noqa: E402

WEB = "https://www.apple.com"
URLS = [
    "/es/retail/storelist/",                      # páginas que descarga el robot
    "/newsroom/rss-feed.rss",
    "/es/today/calendar/",
    "/tmall-x",                                   # prohibidas con comodín `*`
    "/es/shop/browse/overlay/x",
    "/cn/zh/aow/x",
    "/ac/globalnav/2.0/es/images/ac-globalnav/globalnav/search/x",  # Allow más largo gana
]


def main() -> None:
    cliente = ClienteHTTP()
    reglas = cliente.reglas(WEB + "/")
    if reglas.fijo is not None:   # sin red o error HTTP: copia local, para que la demo siga
        print(f"⚠️  {reglas.fijo.motivo}. Uso la copia guardada en tests/fixtures/robots_apple.txt.\n")
        reglas = ReglasRobots.desde_texto((RAIZ / "tests/fixtures/robots_apple.txt").read_text())
    else:
        print(f"✅ robots.txt descargado en directo de {WEB}/robots.txt\n")

    grupo = reglas.grupo_para(cliente.user_agent)
    print(f"Robot (User-Agent): {cliente.user_agent}")
    print(f"Grupo que aplica:   User-agent: {grupo[0] if grupo else '(ninguno)'}\n")

    print(f"{'Decisión':<12} {'URL':<62} Regla que decide")
    print("-" * 130)
    for ruta in URLS:
        d = reglas.decidir(cliente.user_agent, WEB + ruta)
        marca = "✅ PERMITIDA" if d.permitida else "⛔ PROHIBIDA"
        print(f"{marca:<12} {ruta:<62} {d.regla or d.motivo}")


if __name__ == "__main__":
    main()
