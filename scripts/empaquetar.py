"""Genera el .zip de la entrega: `make zip` (CA8.2), sin secretos (CA7.1).

El enunciado pide «un fichero .zip con el código fuente y con la memoria de la práctica en un
fichero .pdf de entre 3 y 5 páginas». Contenido del zip, dentro de la carpeta `NOMBRE/`:
- `Codigo-Fuente/`: los archivos del proyecto (salvo `EXCLUIDOS`, que solo están en el repositorio) según Git (`git ls-files`, más los nuevos que `.gitignore` no excluye);
- la memoria (`../memoria/memoria-academica.pdf`), con el nombre `memoria-<estudiante>.pdf`;
- la especificación (`../SPEC.md`), como `Codigo-Fuente/docs/SPEC.md`.

Antes de crear el zip comprueba que:
- no entra `.env` ni nada de `datos/`, `.venv/`, `entrega/` o `.git/`;
- el valor de TELEGRAM_TOKEN de `.env` no aparece en ningún archivo;
- `.gitignore` no deja fuera ningún archivo de código, de tests o de documentación;
- la memoria existe, es un PDF y tiene de 3 a 5 páginas.
Después repite las dos primeras comprobaciones sobre el zip ya creado. Por último, `make zip`
descomprime el zip en una carpeta temporal y ejecuta los tests, como lo haría el profesor.
Si algo falla, borra el zip y sale con error. Nunca imprime el token.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path, PurePosixPath
from typing import Iterable, Iterator

from dotenv import dotenv_values

RAIZ = Path(__file__).resolve().parent.parent           # carpeta robot/
NOMBRE = "practica2-Enrique_Revueltas_Magdalena(BT0085)"                          # nombre del zip y de su carpeta raíz
DESTINO = RAIZ / "entrega" / f"{NOMBRE}.zip"
MEMORIA_PDF = RAIZ.parent / "memoria" / "memoria-academica.pdf"
SPEC_MD = RAIZ.parent / "SPEC.md"                       # especificación: entra como docs/SPEC.md
CARPETAS_PROHIBIDAS = ("datos", "entrega", ".git")      # en la raíz del proyecto
TOKEN_EJEMPLO = "pon-aqui-el-token"                     # valor de .env.ejemplo: no es un secreto
LARGO_MINIMO_TOKEN = 20                                 # un token real de Telegram tiene unos 46 caracteres
CARPETAS_DE_CODIGO = ("copiloto", "scripts", "tests", "docs")   # nada de aquí puede quedar fuera
BASURA = ("__pycache__", ".pytest_cache")              # se generan al ejecutar: no son código
EXCLUIDOS = ("docs/ADMINISTRACION.md",)                # del repositorio, pero no de la entrega
CODIGO = "Codigo-Fuente"                                # carpeta del código dentro del zip
PAGINAS_MEMORIA = (3, 5)                                # enunciado: memoria en PDF de 3 a 5 páginas
LIMITE_TESTS_S = 600                                    # tiempo máximo de los tests del zip descomprimido


class EntregaInsegura(Exception):
    """El zip llevaría algo prohibido o le faltaría algo obligatorio. `problemas` dice qué y por qué."""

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


def codigo_ignorado(raiz: Path) -> list[str]:
    """Archivos de código, tests o documentación que `.gitignore` deja fuera de la entrega.

    Ejemplo real (13 dic 2026): la regla `datos/` excluía también `tests/datos/`, y el zip
    salía sin el etiquetado de CA2.2. La regla correcta es `/datos/` (solo la raíz).
    """
    orden = ["git", "-C", str(raiz), "ls-files", "-z", "--others", "--ignored", "--exclude-standard"]
    salida = subprocess.run(orden, capture_output=True, check=True).stdout.decode("utf-8")
    ignorados = []
    for ruta in filter(None, salida.split("\0")):
        partes = PurePosixPath(ruta).parts
        if partes[0] in CARPETAS_DE_CODIGO and not set(partes) & set(BASURA) and not ruta.endswith(".pyc"):
            ignorados.append(ruta)
    return sorted(ignorados)


def nombre_memoria(carpeta: str = NOMBRE) -> str:
    """Nombre de la memoria dentro del zip: identifica al estudiante aunque se saque del zip."""
    return f"memoria-{carpeta.removeprefix('practica2-')}.pdf"


def contar_paginas_pdf(datos: bytes) -> int:
    """Páginas de un PDF sin dependencias: cuenta los objetos `/Type /Page` (no `/Pages`).

    Devuelve 0 si no encuentra ninguno (por ejemplo, un PDF con los objetos comprimidos).
    """
    return len(re.findall(rb"/Type\s*/Page(?![A-Za-z])", datos))


def revisar_memoria(memoria: Path) -> tuple[list[str], list[str]]:
    """(problemas, avisos) de la memoria: el enunciado pide un PDF de 3 a 5 páginas."""
    if not memoria.is_file():
        return [f"falta la memoria en PDF ({memoria}): el enunciado pide el código y la memoria"], []
    datos = memoria.read_bytes()
    if not datos.startswith(b"%PDF"):
        return [f"{memoria.name}: no es un archivo PDF"], []
    paginas = contar_paginas_pdf(datos)
    minimo, maximo = PAGINAS_MEMORIA
    if paginas == 0:
        return [], [f"No se han podido contar las páginas de {memoria.name}: comprueba a mano que tiene de {minimo} a {maximo}."]
    if not minimo <= paginas <= maximo:
        return [f"{memoria.name}: tiene {paginas} páginas; el enunciado pide de {minimo} a {maximo}"], []
    return [], []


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
        problemas = rutas_prohibidas(n.removeprefix(f"{carpeta}/{CODIGO}/") for n in nombres)
        problemas += buscar_secretos(((n, zz.read(n)) for n in nombres), secretos)
    return problemas


def empaquetar(
    raiz: Path = RAIZ,
    destino: Path = DESTINO,
    memoria: Path = MEMORIA_PDF,
    carpeta: str = NOMBRE,
    secretos: list[str] | None = None,
    rutas: list[str] | None = None,
    exigir_memoria: bool = True,
) -> tuple[Path, list[str]]:
    """Crea el zip de la entrega y lo comprueba. Devuelve (ruta del zip, avisos).

    Lanza `EntregaInsegura` si el zip llevaría algo prohibido o le faltaría algo obligatorio
    (la memoria en PDF de 3 a 5 páginas, o código que `.gitignore` excluye); en ese caso no
    deja ningún zip.
    """
    avisos: list[str] = []
    secretos = leer_secretos(raiz / ".env") if secretos is None else secretos
    if not secretos:
        avisos.append("No hay token en .env: no se ha podido buscar el token dentro de los archivos.")
    ignorados: list[str] = []
    if rutas is None:
        rutas = [r for r in listar_archivos(raiz) if r not in EXCLUIDOS]
        ignorados = codigo_ignorado(raiz)
        nuevos = listar_archivos(raiz, solo_nuevos=True)
        if nuevos:
            avisos.append(f"{len(nuevos)} archivos aún no están en Git (entran igualmente en el zip): "
                          + ", ".join(nuevos[:8]) + (" …" if len(nuevos) > 8 else ""))

    destino.unlink(missing_ok=True)                     # nunca queda un zip viejo con otro contenido
    problemas = rutas_prohibidas(rutas) + buscar_secretos(_leer(raiz, rutas), secretos)
    problemas += [f"{r}: .gitignore lo deja fuera, pero es código, tests o documentación (revisa .gitignore)"
                  for r in ignorados]
    if exigir_memoria:
        problemas_memoria, avisos_memoria = revisar_memoria(memoria)
        problemas += problemas_memoria
        avisos += avisos_memoria
    if problemas:
        raise EntregaInsegura(problemas)

    archivos = [(raiz / r, f"{carpeta}/{CODIGO}/{r}") for r in rutas]
    if memoria.is_file():
        archivos.append((memoria, f"{carpeta}/{nombre_memoria(carpeta)}"))
    else:
        avisos.append(f"Falta la memoria en PDF ({memoria}): el zip solo lleva el código.")
    if SPEC_MD.is_file() and raiz == RAIZ:
        archivos.append((SPEC_MD, f"{carpeta}/{CODIGO}/docs/SPEC.md"))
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


def probar_zip(destino: Path, carpeta: str = NOMBRE) -> tuple[bool, str]:
    """Descomprime el zip en una carpeta temporal y ejecuta sus tests (sin internet), como lo
    haría el profesor. Devuelve (los tests pasan, salida de pytest).

    Detecta lo que las otras comprobaciones no ven: un archivo que falta en el zip, o un test
    que solo pasa dentro de la carpeta del proyecto.
    """
    entorno = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "TELEGRAM_TOKEN")}
    with tempfile.TemporaryDirectory(prefix="entrega-") as temporal:
        with zipfile.ZipFile(destino) as zz:
            zz.extractall(temporal)
        orden = [sys.executable, "-m", "pytest", "-p", "no:cacheprovider"]   # -q ya está en pytest.ini
        try:
            r = subprocess.run(orden, cwd=Path(temporal) / carpeta / CODIGO, env=entorno, capture_output=True,
                               text=True, timeout=LIMITE_TESTS_S)
        except subprocess.TimeoutExpired:
            return False, f"Los tests no terminaron en {LIMITE_TESTS_S} s."
    return r.returncode == 0, (r.stdout + r.stderr).strip()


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
    print("🧪 Pruebo el zip como lo recibe el profesor: lo descomprimo y ejecuto los tests…")
    correcto, salida = probar_zip(destino)
    if not correcto:
        destino.unlink(missing_ok=True)
        print(salida[-3000:], file=sys.stderr)
        print("❌ No se ha generado la entrega: el zip descomprimido no pasa sus tests.", file=sys.stderr)
        return 1
    print(f"   {(salida.splitlines() or ['tests correctos'])[-1]}")
    with zipfile.ZipFile(destino) as zz:
        total = len(zz.namelist())
    print(f"✅ Entrega creada: {destino.relative_to(RAIZ)} ({total} archivos, "
          f"{destino.stat().st_size / 1024:.0f} KB), sin .env, sin datos/ y sin el token.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
