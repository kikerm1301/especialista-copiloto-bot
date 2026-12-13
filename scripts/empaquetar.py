"""Genera el .zip de la entrega: `make zip` (CA8.2), sin secretos (CA7.1).

Contenido del zip, dentro de la carpeta `practica2-BT0085/`:
- los archivos del proyecto según Git (`git ls-files`, más los nuevos que `.gitignore` no excluye);
- la memoria en PDF (`../memoria/memoria-academica.pdf`), si existe; si no, avisa.

Comprueba dos veces (antes de crear el zip y sobre el zip ya creado):
- que no entra `.env` ni nada de `datos/`, `.venv/`, `entrega/` o `.git/`;
- que el valor de TELEGRAM_TOKEN de `.env` no aparece en ningún archivo empaquetado.
Si algo falla, borra el zip y sale con error. Nunca imprime el token.
"""
from __future__ import annotations

import os
import subprocess
import sys
import zipfile
from pathlib import Path, PurePosixPath
from typing import Iterable, Iterator

from dotenv import dotenv_values

RAIZ = Path(__file__).resolve().parent.parent           # carpeta robot/
NOMBRE = "practica2-BT0085"                             # nombre del zip y de su carpeta raíz
DESTINO = RAIZ / "entrega" / f"{NOMBRE}.zip"
MEMORIA_PDF = RAIZ.parent / "memoria" / "memoria-academica.pdf"
CARPETAS_PROHIBIDAS = ("datos", "entrega", ".git")      # en la raíz del proyecto
TOKEN_EJEMPLO = "pon-aqui-el-token"                     # valor de .env.ejemplo: no es un secreto
LARGO_MINIMO_TOKEN = 20                                 # un token real de Telegram tiene unos 46 caracteres


class EntregaInsegura(Exception):
    """El zip llevaría algo prohibido. `problemas` dice qué archivo y por qué."""

    def __init__(self, problemas: list[str]) -> None:
        super().__init__("\n".join(problemas))
        self.problemas = problemas


def leer_secretos(ruta_env: Path) -> list[str]:
    """Valores que no pueden aparecer en la entrega: TELEGRAM_TOKEN de `.env` (y del entorno, si está)."""
    candidatos = [os.environ.get("TELEGRAM_TOKEN")]
    if ruta_env.is_file():
        candidatos.append(dotenv_values(ruta_env).get("TELEGRAM_TOKEN"))
    limpios = {(v or "").strip() for v in candidatos}
    return sorted(v for v in limpios if v != TOKEN_EJEMPLO and len(v) >= LARGO_MINIMO_TOKEN)


def listar_archivos(raiz: Path, solo_nuevos: bool = False) -> list[str]:
    """Rutas relativas (con /) de los archivos del proyecto: los de Git y los nuevos no ignorados.

    Con `solo_nuevos`, solo los que aún no están en Git (para avisar de que falta un commit).
    """
    orden = ["git", "-C", str(raiz), "ls-files", "-z", "--others", "--exclude-standard"]
    if not solo_nuevos:
        orden.append("--cached")
    salida = subprocess.run(orden, capture_output=True, check=True).stdout.decode("utf-8")
    return sorted({r for r in salida.split("\0") if r and (raiz / r).is_file()})


def rutas_prohibidas(rutas: Iterable[str]) -> list[str]:
    """`.env` en cualquier carpeta, `.venv/` en cualquier nivel y datos/, entrega/ o .git/ en la raíz."""
    problemas = []
    for ruta in rutas:
        partes = PurePosixPath(ruta).parts
        if not partes:
            continue
        if partes[-1] == ".env":
            problemas.append(f"{ruta}: el archivo .env guarda el token y nunca entra en la entrega (CA7.1)")
        elif ".venv" in partes:
            problemas.append(f"{ruta}: el entorno virtual .venv/ no entra en la entrega")
        elif partes[0] in CARPETAS_PROHIBIDAS:
            problemas.append(f"{ruta}: la carpeta {partes[0]}/ no entra en la entrega (CA8.2)")
    return problemas


def buscar_secretos(contenidos: Iterable[tuple[str, bytes]], secretos: list[str]) -> list[str]:
    """Archivos cuyo contenido incluye un secreto. El mensaje nombra el archivo, nunca el secreto."""
    patrones = [s.encode("utf-8") for s in secretos if s]
    return [
        f"{nombre}: contiene el token de Telegram (CA7.1)"
        for nombre, datos in contenidos
        if any(p in datos for p in patrones)
    ]


def _leer(raiz: Path, rutas: Iterable[str]) -> Iterator[tuple[str, bytes]]:
    for ruta in rutas:
        yield ruta, (raiz / ruta).read_bytes()


def crear_zip(destino: Path, archivos: list[tuple[Path, str]]) -> None:
    """Escribe el zip con los pares (archivo en disco, nombre dentro del zip)."""
    destino.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(destino, "w", compression=zipfile.ZIP_DEFLATED) as zz:
        for origen, nombre in archivos:
            zz.write(origen, nombre)


def revisar_zip(destino: Path, secretos: list[str], carpeta: str = NOMBRE) -> list[str]:
    """Segunda comprobación, sobre el zip ya creado: nombre y contenido de cada archivo."""
    with zipfile.ZipFile(destino) as zz:
        nombres = [n for n in zz.namelist() if not n.endswith("/")]
        problemas = rutas_prohibidas(n.removeprefix(f"{carpeta}/") for n in nombres)
        problemas += buscar_secretos(((n, zz.read(n)) for n in nombres), secretos)
    return problemas


def empaquetar(
    raiz: Path = RAIZ,
    destino: Path = DESTINO,
    memoria: Path = MEMORIA_PDF,
    carpeta: str = NOMBRE,
    secretos: list[str] | None = None,
    rutas: list[str] | None = None,
) -> tuple[Path, list[str]]:
    """Crea el zip de la entrega y lo comprueba. Devuelve (ruta del zip, avisos).

    Lanza `EntregaInsegura` si el zip llevaría algo prohibido; en ese caso no deja ningún zip.
    """
    avisos: list[str] = []
    secretos = leer_secretos(raiz / ".env") if secretos is None else secretos
    if not secretos:
        avisos.append("No hay token en .env: no se ha podido buscar el token dentro de los archivos.")
    if rutas is None:
        rutas = listar_archivos(raiz)
        nuevos = listar_archivos(raiz, solo_nuevos=True)
        if nuevos:
            avisos.append(f"{len(nuevos)} archivos aún no están en Git (entran igualmente en el zip): "
                          + ", ".join(nuevos[:8]) + (" …" if len(nuevos) > 8 else ""))

    destino.unlink(missing_ok=True)                     # nunca queda un zip viejo con otro contenido
    problemas = rutas_prohibidas(rutas) + buscar_secretos(_leer(raiz, rutas), secretos)
    if problemas:
        raise EntregaInsegura(problemas)

    archivos = [(raiz / r, f"{carpeta}/{r}") for r in rutas]
    if memoria.is_file():
        archivos.append((memoria, f"{carpeta}/{memoria.name}"))
    else:
        avisos.append(f"Falta la memoria en PDF ({memoria}): el zip solo lleva el código.")
    try:
        crear_zip(destino, archivos)
        problemas = revisar_zip(destino, secretos, carpeta)
    except BaseException:
        destino.unlink(missing_ok=True)
        raise
    if problemas:
        destino.unlink(missing_ok=True)
        raise EntregaInsegura(problemas)
    return destino, avisos


def main() -> int:
    try:
        destino, avisos = empaquetar()
    except EntregaInsegura as exc:
        print("❌ No se ha generado la entrega. Problemas:", file=sys.stderr)
        for problema in exc.problemas:
            print(f"   - {problema}", file=sys.stderr)
        return 1
    except (OSError, subprocess.CalledProcessError) as exc:
        print(f"❌ No se ha generado la entrega: {exc}", file=sys.stderr)
        return 1
    for aviso in avisos:
        print(f"⚠️  {aviso}")
    with zipfile.ZipFile(destino) as zz:
        total = len(zz.namelist())
    print(f"✅ Entrega creada: {destino.relative_to(RAIZ)} ({total} archivos, "
          f"{destino.stat().st_size / 1024:.0f} KB), sin .env, sin datos/ y sin el token.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
