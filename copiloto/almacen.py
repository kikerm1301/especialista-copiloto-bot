"""Almacén SQLite del robot: memoria entre ejecuciones (CA1.1, CA6.1).

Reglas de privacidad (CA1c.4, CA1d.4): aquí no se guarda ningún dato de clientes.
Las guías de cita y la orientación AppleCare+ solo suman contadores por tipo.

Una sola conexión protegida con un cerrojo: el bot lee desde el bucle asyncio y la
recogida escribe desde otro hilo.
"""
from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable, Iterator

from .fuentes.base import Elemento, ahora_iso
from .modelo import PRIORIDADES

ESQUEMA = """
CREATE TABLE IF NOT EXISTS elementos (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    fuente      TEXT NOT NULL,
    id_externo  TEXT NOT NULL,
    titulo      TEXT NOT NULL,
    url         TEXT NOT NULL DEFAULT '',
    fecha       TEXT NOT NULL DEFAULT '',
    detalle     TEXT NOT NULL DEFAULT '',
    datos       TEXT NOT NULL DEFAULT '{}',
    recogido    TEXT NOT NULL,
    familia     TEXT NOT NULL DEFAULT 'Otros',
    prioridad   TEXT NOT NULL DEFAULT 'noticia',
    traza       TEXT NOT NULL DEFAULT '{}',
    notificado  INTEGER NOT NULL DEFAULT 0,
    UNIQUE (fuente, id_externo)
);
CREATE INDEX IF NOT EXISTS idx_elementos_pendientes ON elementos (notificado, prioridad);
CREATE TABLE IF NOT EXISTS tiendas (
    slug        TEXT PRIMARY KEY,
    nombre      TEXT NOT NULL,
    ciudad      TEXT NOT NULL DEFAULT '',
    provincia   TEXT NOT NULL DEFAULT '',
    telefono    TEXT NOT NULL DEFAULT '',
    direccion   TEXT NOT NULL DEFAULT '',
    url         TEXT NOT NULL DEFAULT '',
    horario     TEXT NOT NULL DEFAULT '[]',
    actualizado TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sesiones (
    tienda      TEXT NOT NULL,
    id_externo  TEXT NOT NULL,
    inicio      TEXT NOT NULL,
    fin         TEXT NOT NULL DEFAULT '',
    titulo      TEXT NOT NULL,
    descripcion TEXT NOT NULL DEFAULT '',
    tema        TEXT NOT NULL DEFAULT '',
    url         TEXT NOT NULL DEFAULT '',
    recogido    TEXT NOT NULL,
    PRIMARY KEY (tienda, id_externo)
);
CREATE TABLE IF NOT EXISTS contadores (
    tipo   TEXT NOT NULL,
    clave  TEXT NOT NULL,
    n      INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (tipo, clave)
);
CREATE TABLE IF NOT EXISTS errores (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    fuente   TEXT NOT NULL,
    momento  TEXT NOT NULL,
    mensaje  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS ejecuciones (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    inicio   TEXT NOT NULL,
    fin      TEXT NOT NULL,
    resumen  TEXT NOT NULL DEFAULT '{}'
);
"""

_ORDEN_SQL = "CASE prioridad " + " ".join(
    f"WHEN '{codigo}' THEN {orden}" for codigo, (_, _, orden) in PRIORIDADES.items()
) + " ELSE 99 END"


def _fila(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    d = dict(row)
    for campo in ("datos", "traza", "horario", "resumen"):
        if campo in d and isinstance(d[campo], str):
            try:
                d[campo] = json.loads(d[campo])
            except json.JSONDecodeError:
                pass
    return d


class Almacen:
    """Acceso a la base de datos. Usa `Almacen(":memory:")` en los tests."""

    def __init__(self, ruta: str | Path = ":memory:") -> None:
        if str(ruta) != ":memory:":
            Path(ruta).parent.mkdir(parents=True, exist_ok=True)
        self._con = sqlite3.connect(str(ruta), check_same_thread=False)
        self._con.row_factory = sqlite3.Row
        self._cerrojo = threading.RLock()
        with self._tx() as c:
            c.executescript(ESQUEMA)

    @contextmanager
    def _tx(self) -> Iterator[sqlite3.Connection]:
        with self._cerrojo:
            try:
                yield self._con
                self._con.commit()
            except Exception:
                self._con.rollback()
                raise

    def cerrar(self) -> None:
        with self._cerrojo:
            self._con.close()

    # ------------------------------------------------------------------ elementos
    def existe(self, fuente: str, id_externo: str) -> bool:
        with self._tx() as c:
            return c.execute(
                "SELECT 1 FROM elementos WHERE fuente=? AND id_externo=?", (fuente, id_externo)
            ).fetchone() is not None

    def esta_vacia(self, fuente: str) -> bool:
        """True si la fuente no tiene ningún elemento guardado (primera recogida)."""
        with self._tx() as c:
            return c.execute("SELECT 1 FROM elementos WHERE fuente=? LIMIT 1", (fuente,)).fetchone() is None

    def guardar_elemento(
        self,
        e: Elemento,
        familia: str,
        prioridad: str,
        traza: dict[str, Any],
        notificado: bool = False,
    ) -> int | None:
        """Guarda un elemento nuevo. Devuelve su id, o None si ya existía (sin duplicados, CA1.1)."""
        with self._tx() as c:
            cur = c.execute(
                """INSERT OR IGNORE INTO elementos
                   (fuente, id_externo, titulo, url, fecha, detalle, datos, recogido,
                    familia, prioridad, traza, notificado)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    e.fuente, e.id_externo, e.titulo, e.url, e.fecha, e.detalle,
                    json.dumps(e.datos, ensure_ascii=False), e.recogido,
                    familia, prioridad, json.dumps(traza, ensure_ascii=False), int(notificado),
                ),
            )
            return cur.lastrowid if cur.rowcount == 1 else None

    def elemento(self, id_: int) -> dict[str, Any] | None:
        with self._tx() as c:
            return _fila(c.execute("SELECT * FROM elementos WHERE id=?", (id_,)).fetchone())

    def pendientes(self) -> list[dict[str, Any]]:
        """Elementos aún no enviados en un resumen, ordenados por prioridad y fecha."""
        with self._tx() as c:
            rows = c.execute(
                f"SELECT * FROM elementos WHERE notificado=0 ORDER BY {_ORDEN_SQL}, fecha DESC, id DESC"
            ).fetchall()
        return [_fila(r) for r in rows]

    def marcar_notificados(self, ids: Iterable[int]) -> None:
        ids = list(ids)
        if not ids:
            return
        with self._tx() as c:
            c.executemany("UPDATE elementos SET notificado=1 WHERE id=?", [(i,) for i in ids])

    def buscar(
        self,
        fuente: str | None = None,
        familia: str | None = None,
        prioridad: str | None = None,
        desde_recogido: str | None = None,
        limite: int = 10,
    ) -> list[dict[str, Any]]:
        """Consulta flexible para los comandos. Orden: fecha publicada más reciente primero."""
        condiciones, args = [], []
        for col, val in (("fuente", fuente), ("familia", familia), ("prioridad", prioridad)):
            if val is not None:
                condiciones.append(f"{col}=?")
                args.append(val)
        if desde_recogido:
            condiciones.append("recogido>=?")
            args.append(desde_recogido)
        where = ("WHERE " + " AND ".join(condiciones)) if condiciones else ""
        with self._tx() as c:
            rows = c.execute(
                f"SELECT * FROM elementos {where} ORDER BY fecha DESC, id DESC LIMIT ?", (*args, limite)
            ).fetchall()
        return [_fila(r) for r in rows]

    def todos(self, fuente: str | None = None) -> list[dict[str, Any]]:
        """Todos los elementos (para estadísticas)."""
        with self._tx() as c:
            if fuente:
                rows = c.execute("SELECT * FROM elementos WHERE fuente=? ORDER BY fecha", (fuente,)).fetchall()
            else:
                rows = c.execute("SELECT * FROM elementos ORDER BY fecha").fetchall()
        return [_fila(r) for r in rows]

    def contar_elementos(self) -> dict[str, int]:
        with self._tx() as c:
            return {r[0]: r[1] for r in c.execute("SELECT fuente, COUNT(*) FROM elementos GROUP BY fuente")}

    # -------------------------------------------------------------------- tiendas
    def guardar_tienda(
        self,
        slug: str,
        nombre: str,
        horario: list[dict[str, Any]],
        ciudad: str = "",
        provincia: str = "",
        telefono: str = "",
        direccion: str = "",
        url: str = "",
    ) -> list[dict[str, Any]] | None:
        """Guarda la tienda y devuelve el horario ANTERIOR (None si la tienda es nueva)."""
        with self._tx() as c:
            fila = c.execute("SELECT horario FROM tiendas WHERE slug=?", (slug,)).fetchone()
            anterior = json.loads(fila["horario"]) if fila else None
            c.execute(
                """INSERT INTO tiendas (slug, nombre, ciudad, provincia, telefono, direccion, url, horario, actualizado)
                   VALUES (?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(slug) DO UPDATE SET nombre=excluded.nombre, ciudad=excluded.ciudad,
                     provincia=excluded.provincia, telefono=excluded.telefono, direccion=excluded.direccion,
                     url=excluded.url, horario=excluded.horario, actualizado=excluded.actualizado""",
                (slug, nombre, ciudad, provincia, telefono, direccion, url,
                 json.dumps(horario, ensure_ascii=False), ahora_iso()),
            )
            return anterior

    def tienda(self, slug: str) -> dict[str, Any] | None:
        with self._tx() as c:
            return _fila(c.execute("SELECT * FROM tiendas WHERE slug=?", (slug,)).fetchone())

    def tiendas(self, provincia: str | None = None) -> list[dict[str, Any]]:
        with self._tx() as c:
            if provincia:
                rows = c.execute(
                    "SELECT * FROM tiendas WHERE lower(provincia)=lower(?) ORDER BY nombre", (provincia,)
                ).fetchall()
            else:
                rows = c.execute("SELECT * FROM tiendas ORDER BY provincia, nombre").fetchall()
        return [_fila(r) for r in rows]

    # ------------------------------------------------------------------- sesiones
    def reemplazar_sesiones(self, tienda: str, sesiones: list[dict[str, Any]]) -> int:
        """Sustituye las sesiones de una tienda por las recogidas ahora. Devuelve cuántas guarda.

        Cada sesión es un dict con: id_externo, inicio (ISO), fin, titulo, descripcion, tema, url.
        """
        momento = ahora_iso()
        with self._tx() as c:
            c.execute("DELETE FROM sesiones WHERE tienda=?", (tienda,))
            c.executemany(
                """INSERT OR REPLACE INTO sesiones
                   (tienda, id_externo, inicio, fin, titulo, descripcion, tema, url, recogido)
                   VALUES (?,?,?,?,?,?,?,?,?)""",
                [
                    (tienda, s["id_externo"], s["inicio"], s.get("fin", ""), s["titulo"],
                     s.get("descripcion", ""), s.get("tema", ""), s.get("url", ""), momento)
                    for s in sesiones
                ],
            )
            return len(sesiones)

    def sesiones(self, tienda: str, dia: str | None = None, limite: int = 50) -> list[dict[str, Any]]:
        """Sesiones de una tienda, por orden de inicio. `dia` = 'AAAA-MM-DD' filtra un día."""
        with self._tx() as c:
            if dia:
                rows = c.execute(
                    "SELECT * FROM sesiones WHERE tienda=? AND substr(inicio,1,10)=? ORDER BY inicio LIMIT ?",
                    (tienda, dia, limite),
                ).fetchall()
            else:
                rows = c.execute(
                    "SELECT * FROM sesiones WHERE tienda=? ORDER BY inicio LIMIT ?", (tienda, limite)
                ).fetchall()
        return [_fila(r) for r in rows]

    def todas_las_sesiones(self) -> list[dict[str, Any]]:
        with self._tx() as c:
            return [_fila(r) for r in c.execute("SELECT * FROM sesiones ORDER BY tienda, inicio").fetchall()]

    # ----------------------------------------------------------------- contadores
    def incrementar(self, tipo: str, clave: str) -> None:
        """Suma 1 a un contador anónimo (p. ej. tipo='cita', clave='parquesur')."""
        with self._tx() as c:
            c.execute(
                """INSERT INTO contadores (tipo, clave, n) VALUES (?,?,1)
                   ON CONFLICT(tipo, clave) DO UPDATE SET n=n+1""",
                (tipo, clave),
            )

    def contadores(self, tipo: str) -> dict[str, int]:
        with self._tx() as c:
            return {
                r["clave"]: r["n"]
                for r in c.execute("SELECT clave, n FROM contadores WHERE tipo=? ORDER BY n DESC", (tipo,))
            }

    # ------------------------------------------------------------ errores y runs
    def registrar_error(self, fuente: str, mensaje: str) -> None:
        with self._tx() as c:
            c.execute(
                "INSERT INTO errores (fuente, momento, mensaje) VALUES (?,?,?)",
                (fuente, ahora_iso(), mensaje[:2000]),
            )

    def errores_recientes(self, limite: int = 10) -> list[dict[str, Any]]:
        with self._tx() as c:
            return [_fila(r) for r in c.execute(
                "SELECT * FROM errores ORDER BY id DESC LIMIT ?", (limite,)
            ).fetchall()]

    def registrar_ejecucion(self, inicio: str, fin: str, resumen: dict[str, Any]) -> None:
        with self._tx() as c:
            c.execute(
                "INSERT INTO ejecuciones (inicio, fin, resumen) VALUES (?,?,?)",
                (inicio, fin, json.dumps(resumen, ensure_ascii=False)),
            )

    def ultima_ejecucion(self) -> dict[str, Any] | None:
        with self._tx() as c:
            return _fila(c.execute("SELECT * FROM ejecuciones ORDER BY id DESC LIMIT 1").fetchone())


def hace(dias: int = 0, horas: int = 0) -> str:
    """Instante ISO (UTC) de hace N días/horas, para filtrar por `recogido`."""
    return (datetime.now(timezone.utc) - timedelta(days=dias, hours=horas)).isoformat(timespec="seconds")
