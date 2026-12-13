"""Un ciclo completo de percepción → decisión → memoria (Tema 4).

`ejecutar_recogida()`:
1. Percepción: pide a cada fuente sus elementos. Cada fuente va en su propio
   try/except: si una falla, el robot registra el error y sigue con las demás (CA1.2).
2. Decisión: clasifica cada elemento con las reglas (R2) y construye su traza (R6).
3. Memoria: guarda en SQLite solo lo nuevo, sin duplicados (CA1.1), y decide qué se
   avisa al momento: 🔴 seguridad nuevo y 🏬 cambio de horario de una tienda (CA1b.1).

Línea base: en la primera recogida de una fuente, lo publicado antes de
`config.dias_novedad_inicial` días se guarda como histórico (ya notificado). Así la
primera ejecución no envía cientos de avisos.
"""
from __future__ import annotations

import logging
import re
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta
from typing import Any, Iterable
from zoneinfo import ZoneInfo

from .almacen import Almacen
from .clasificador import clasificar
from .config import Config
from .fuentes.base import Elemento, ahora_iso
from .trazas import MESES, construir_traza, leer_fecha

log = logging.getLogger(__name__)

# Prioridades que el bot avisa en cuanto termina la recogida (el resto espera al resumen).
PRIORIDADES_DE_AVISO = frozenset({"seguridad", "tienda"})


@dataclass
class InformeRecogida:
    nuevos: list[int] = field(default_factory=list)        # ids guardados ahora (incluye la línea base)
    alertas: list[int] = field(default_factory=list)       # ids que el bot avisa al momento
    errores: dict[str, str] = field(default_factory=dict)  # fuente -> mensaje de error
    por_fuente: dict[str, int] = field(default_factory=dict)  # fuente -> elementos recibidos
    historicos: int = 0                                     # de `nuevos`, cuántos son línea base
    inicio: str = ""
    fin: str = ""

    def como_dict(self) -> dict[str, Any]:
        """Resumen para la tabla `ejecuciones` (sin las listas de ids)."""
        d = asdict(self)
        d["nuevos"] = len(self.nuevos)
        d["alertas"] = len(self.alertas)
        return d

    def texto(self) -> str:
        """Una línea legible para el registro o para `python -m copiloto recoger`."""
        fuentes = " · ".join(f"{f} {n}" for f, n in self.por_fuente.items()) or "ninguna"
        texto = (
            f"Recogida: {len(self.nuevos)} nuevos ({self.historicos} históricos de línea base), "
            f"{len(self.alertas)} avisos. Recibidos por fuente: {fuentes}."
        )
        if self.errores:
            texto += " Errores: " + "; ".join(f"{f}: {m}" for f, m in self.errores.items())
        return texto


# ------------------------------------------------------------------------ fuentes
def fuentes_por_defecto(cliente: Any = None) -> list[Any]:
    """Las 5 fuentes reales, con un único cliente HTTP compartido (CA1.3).

    Las clases se importan aquí dentro: así este módulo se puede probar sin ellas.
    `FuenteSesiones` se crea sin tiendas: `ejecutar_recogida` le pasa las tiendas guardadas.
    """
    from .fuentes.http import ClienteHTTP
    from .fuentes.noticias import FuenteNoticias
    from .fuentes.seguridad import FuenteSeguridad
    from .fuentes.sesiones import FuenteSesiones
    from .fuentes.tiendas import FuenteTiendas
    from .fuentes.versiones import FuenteVersiones

    cliente = cliente or ClienteHTTP()
    return [
        FuenteSeguridad(cliente=cliente),
        FuenteVersiones(cliente=cliente),
        FuenteNoticias(cliente=cliente),
        FuenteTiendas(cliente=cliente),
        FuenteSesiones(cliente=cliente),
    ]


# ------------------------------------------------------------------- recogida
def ejecutar_recogida(
    almacen: Almacen,
    fuentes: Iterable[Any] | None = None,
    config: Config | None = None,
    *,
    ahora: datetime | None = None,
) -> InformeRecogida:
    """Ejecuta una recogida completa y devuelve el informe. `ahora` solo sirve para los tests."""
    config = config or Config()
    fuentes = list(fuentes) if fuentes is not None else fuentes_por_defecto()
    ahora = ahora or datetime.now(ZoneInfo(config.zona_horaria))
    hoy = ahora.date()
    limite_historico = hoy - timedelta(days=config.dias_novedad_inicial)
    informe = InformeRecogida(inicio=ahora_iso())

    # Las sesiones van al final: necesitan la lista de tiendas ya guardada.
    for fuente in sorted(fuentes, key=lambda f: getattr(f, "nombre", "") == "sesiones"):
        nombre = getattr(fuente, "nombre", type(fuente).__name__)
        try:
            if nombre == "sesiones":
                _preparar_sesiones(fuente, almacen)
            elementos = list(fuente.recoger() or [])
            informe.por_fuente[nombre] = len(elementos)
            if nombre == "tiendas":
                _procesar_tiendas(elementos, almacen, informe, hoy)
            elif nombre == "sesiones":
                _procesar_sesiones(elementos, almacen, getattr(fuente, "correctas", None))
            else:
                _procesar_elementos(nombre, elementos, almacen, informe, limite_historico)
        except Exception as exc:          # CA1.2: una fuente que falla no para la recogida
            mensaje = f"{type(exc).__name__}: {exc}"
            log.warning("La fuente %s ha fallado: %s", nombre, mensaje)
            almacen.registrar_error(nombre, mensaje)
            informe.errores[nombre] = mensaje

    informe.fin = ahora_iso()
    almacen.registrar_ejecucion(informe.inicio, informe.fin, informe.como_dict())
    log.info(informe.texto())
    return informe


def _guardar(e: Elemento, almacen: Almacen, informe: InformeRecogida, linea_base: bool = False) -> None:
    """Decide (clasifica y traza) y guarda un elemento. Si ya existía, no hace nada (CA1.1).

    Se comprueba antes de insertar: así solo se decide sobre lo nuevo y los INSERT
    ignorados no consumen ids de SQLite (los ids de `/porque` siguen siendo cortos).
    """
    if almacen.existe(e.fuente, e.id_externo):
        return
    c = clasificar(e)
    alerta = not linea_base and c.prioridad in PRIORIDADES_DE_AVISO
    traza = construir_traza(e, c, linea_base=linea_base, alerta=alerta)
    id_ = almacen.guardar_elemento(e, c.familia, c.prioridad, traza, notificado=linea_base)
    if id_ is None:
        return
    informe.nuevos.append(id_)
    if linea_base:
        informe.historicos += 1
    if alerta:
        informe.alertas.append(id_)


def _procesar_elementos(
    nombre: str, elementos: list[Elemento], almacen: Almacen, informe: InformeRecogida, limite_historico: date
) -> None:
    primera = almacen.esta_vacia(nombre)      # se mira ANTES de guardar el primero
    for e in elementos:
        # En la primera recogida, lo anterior al límite (o sin fecha) es histórico.
        fecha = leer_fecha(e.fecha)
        linea_base = primera and (fecha is None or fecha < limite_historico)
        _guardar(e, almacen, informe, linea_base)


# ------------------------------------------------------------- tiendas (CA1b.1)
def _norm_horas(horas: Any) -> str:
    """'10:00 - 22:00' y '10:00–22:00' son el mismo horario."""
    return re.sub(r"\s*[-–—]\s*", "–", str(horas or "").strip()).lower()


def _clave_dia(h: dict[str, Any]) -> str:
    return h.get("fecha") or str(h.get("dia", "")).strip().lower()


def etiqueta_dia(h: dict[str, Any]) -> str:
    """'24 dic', 'lunes' o 'Domingo 13 dic' (nombre del día y fecha si hay las dos)."""
    dia = str(h.get("dia") or "").strip()
    d = leer_fecha(h.get("fecha"))
    if d is None:
        return dia
    corta = f"{d.day} {MESES[d.month - 1]}"
    return dia if corta in dia else f"{dia} {corta}".strip()


def cambios_de_horario(
    anterior: list[dict[str, Any]] | None, nuevo: list[dict[str, Any]], hoy: date
) -> list[dict[str, Any]]:
    """Días del horario nuevo que hay que avisar (CA1b.1). Compara día a día.

    - El mismo día (misma fecha o mismo día de la semana) con otras horas → cambio.
    - Un día especial que antes no estaba (p. ej., un festivo nuevo) → cambio.
    - No avisa de: días ya pasados, días normales que solo entran en la ventana de
      fechas, días que desaparecen, ni comparaciones sin horario anterior o nuevo.
    """
    if not anterior or not nuevo:
        return []
    previo = {_clave_dia(h): h for h in anterior}
    cambios = []
    for h in nuevo:
        fecha = leer_fecha(h.get("fecha"))
        if fecha is not None and fecha < hoy:
            continue
        antes = previo.get(_clave_dia(h))
        if antes is None:
            if h.get("especial"):
                cambios.append({**h, "antes": None, "etiqueta": etiqueta_dia(h)})
        elif _norm_horas(antes.get("horas")) != _norm_horas(h.get("horas")):
            cambios.append({**h, "antes": antes.get("horas"), "etiqueta": etiqueta_dia(h)})
    return cambios


def alerta_de_horario(tienda: Elemento, nombre: str, slug: str, cambios: list[dict[str, Any]],
                      hoy: date, momento: str) -> Elemento:
    """Elemento 🏬 con la tienda, el día y el horario nuevo (CA1b.1)."""
    nuevo = "; ".join(f"{c['etiqueta']} {c.get('horas', '')}" for c in cambios)
    detalle = "; ".join(
        f"{c['etiqueta']}: {c.get('horas', '')} (antes: {c.get('antes') or 'sin horario especial'})" for c in cambios
    )
    return Elemento(
        fuente="tiendas",
        id_externo=f"horario:{slug}:{momento}",     # una alerta por tienda y recogida con cambios
        titulo=f"{nombre} · nuevo horario: {nuevo}",
        url=tienda.url,
        fecha=hoy.isoformat(),
        detalle=detalle,
        datos={"tienda": slug, "nombre": nombre, "cambios": cambios},
    )


def _procesar_tiendas(elementos: list[Elemento], almacen: Almacen, informe: InformeRecogida, hoy: date) -> None:
    """Guarda las tiendas (no van a `elementos`) y crea una alerta 🏬 si cambió su horario."""
    for e in elementos:
        d = e.datos or {}
        slug = d.get("slug") or e.id_externo
        nombre = d.get("nombre") or e.titulo
        horario = list(d.get("horario") or [])
        if not horario:                     # la página no trajo horario: conserva el último conocido
            previa = almacen.tienda(slug)
            horario = previa["horario"] if previa else []
        anterior = almacen.guardar_tienda(
            slug, nombre, horario,
            ciudad=d.get("ciudad", ""), provincia=d.get("provincia", ""),
            telefono=d.get("telefono", ""), direccion=d.get("direccion", ""), url=e.url,
        )
        if anterior is None:                # tienda nueva: no hay horario con el que comparar
            continue
        cambios = cambios_de_horario(anterior, horario, hoy)
        if cambios:
            _guardar(alerta_de_horario(e, nombre, slug, cambios, hoy, informe.inicio), almacen, informe)


# --------------------------------------------------------------------- sesiones
def _preparar_sesiones(fuente: Any, almacen: Almacen) -> None:
    """Si la fuente de sesiones no tiene tiendas asignadas, le pasa las guardadas."""
    if hasattr(fuente, "slugs") and not fuente.slugs:
        slugs = [t["slug"] for t in almacen.tiendas()]
        if slugs:
            fuente.slugs = slugs


def _procesar_sesiones(elementos: list[Elemento], almacen: Almacen, correctas: list[str] | None = None) -> None:
    """Agrupa las sesiones por tienda y sustituye las guardadas (no van a `elementos`).

    `correctas`: tiendas que la fuente leyó bien. Si una no trae sesiones, se vacían las
    suyas. Una tienda que falló conserva las sesiones anteriores.
    """
    por_tienda: dict[str, list[dict[str, Any]]] = {slug: [] for slug in correctas or []}
    for e in elementos:
        d = e.datos or {}
        tienda = d.get("tienda") or e.id_externo.split(":", 1)[0]
        por_tienda.setdefault(tienda, []).append({
            "id_externo": e.id_externo,
            "inicio": d.get("inicio") or e.fecha,
            "fin": d.get("fin") or "",
            "titulo": d.get("titulo") or e.titulo,
            "descripcion": d.get("descripcion") or e.detalle,
            "tema": d.get("tema") or "",
            "url": e.url,
        })
    for tienda, sesiones in por_tienda.items():
        almacen.reemplazar_sesiones(tienda, sesiones)
