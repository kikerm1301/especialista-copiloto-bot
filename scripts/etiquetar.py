"""CA2.2: el ingeniero etiqueta a mano 20 elementos reales (`make etiquetar`).

Para cada título, el script pide la familia y la prioridad con un número. No muestra lo
que decide el robot, para no influir en la etiqueta. Guarda el CSV después de cada
respuesta: puedes salir con «q» y seguir más tarde desde donde lo dejaste.

Uso:
    make etiquetar                    # solo los elementos sin etiquetar
    .venv/bin/python scripts/etiquetar.py --todas    # repasa también los ya etiquetados
"""
from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path
from typing import Callable

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from copiloto.modelo import FAMILIAS, PRIORIDADES  # noqa: E402

RUTA_CSV = RAIZ / "tests" / "datos" / "etiquetado_ingeniero.csv"
CAMPOS = ["fuente", "titulo", "familia", "prioridad"]
OPCIONES_FAMILIA = list(FAMILIAS)
OPCIONES_PRIORIDAD = list(PRIORIDADES)          # seguridad, tienda, final, beta, noticia
SALIR = "q"


def leer(ruta: Path = RUTA_CSV) -> list[dict[str, str]]:
    with open(ruta, encoding="utf-8", newline="") as f:
        return [{c: (fila.get(c) or "").strip() for c in CAMPOS} for fila in csv.DictReader(f)]


def guardar(filas: list[dict[str, str]], ruta: Path = RUTA_CSV) -> None:
    with open(ruta, "w", encoding="utf-8", newline="") as f:
        escritor = csv.DictWriter(f, fieldnames=CAMPOS)
        escritor.writeheader()
        escritor.writerows(filas)


def completa(fila: dict[str, str]) -> bool:
    return bool(fila["familia"] and fila["prioridad"])


def _texto_opciones(opciones: list[str], nombres: dict[str, str]) -> str:
    return "  ".join(f"{i}) {nombres.get(o, o)}" for i, o in enumerate(opciones, 1))


def preguntar(
    pregunta: str,
    opciones: list[str],
    nombres: dict[str, str],
    actual: str,
    entrada: Callable[[str], str],
    salida: Callable[[str], None],
) -> str | None:
    """Pide un número. Devuelve la opción elegida, '' para saltar o None para salir."""
    ayuda = "Enter = saltar" if not actual else f"Enter = mantener «{actual}»"
    salida(f"{pregunta}: {_texto_opciones(opciones, nombres)}")
    while True:
        respuesta = entrada(f"  Número ({ayuda}, {SALIR} = guardar y salir): ").strip().lower()
        if respuesta == SALIR:
            return None
        if respuesta == "":
            return actual
        if respuesta.isdigit() and 1 <= int(respuesta) <= len(opciones):
            return opciones[int(respuesta) - 1]
        salida(f"  Escribe un número del 1 al {len(opciones)}.")


def etiquetar(
    filas: list[dict[str, str]],
    ruta: Path = RUTA_CSV,
    todas: bool = False,
    entrada: Callable[[str], str] = input,
    salida: Callable[[str], None] = print,
) -> int:
    """Recorre las filas y guarda cada etiqueta en cuanto se responde. Devuelve cuántas están completas."""
    nombres_prioridad = {p: f"{e} {n}" for p, (e, n, _) in PRIORIDADES.items()}
    nombres_familia = {f: f for f in FAMILIAS}
    pendientes = [i for i, f in enumerate(filas) if todas or not completa(f)]
    salida(f"Etiquetado de CA2.2: {len(filas)} elementos, {sum(map(completa, filas))} ya completos.")
    salida("Para cada título, elige la familia y la prioridad que pondrías tú.\n")
    for i in pendientes:
        fila = filas[i]
        salida(f"[{i + 1}/{len(filas)}] Fuente: {fila['fuente']}")
        salida(f"  Título: {fila['titulo']}")
        familia = preguntar("Familia", OPCIONES_FAMILIA, nombres_familia, fila["familia"], entrada, salida)
        if familia is None:
            break
        prioridad = preguntar("Prioridad", OPCIONES_PRIORIDAD, nombres_prioridad, fila["prioridad"],
                              entrada, salida)
        if prioridad is None:
            break
        fila["familia"], fila["prioridad"] = familia, prioridad
        guardar(filas, ruta)
        salida("  Guardado.\n" if completa(fila) else "  Pendiente (le falta una etiqueta).\n")
    hechas = sum(map(completa, filas))
    salida(f"Etiquetas completas: {hechas}/{len(filas)}. Archivo: {ruta}")
    if hechas == len(filas):
        salida("Listo. Ejecuta «make check» para ver el resultado de CA2.2.")
    else:
        salida("Faltan etiquetas. Vuelve a ejecutar «make etiquetar» para seguir.")
    return hechas


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Etiquetado manual de CA2.2")
    parser.add_argument("--todas", action="store_true", help="repasa también los elementos ya etiquetados")
    parser.add_argument("--csv", type=Path, default=RUTA_CSV, help="ruta del CSV")
    args = parser.parse_args(argv)
    filas = leer(args.csv)
    try:
        etiquetar(filas, args.csv, todas=args.todas)
    except (KeyboardInterrupt, EOFError):
        print("\nInterrumpido. Las etiquetas respondidas ya están guardadas.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
