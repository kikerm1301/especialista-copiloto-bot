"""Análisis de datos (R5) con pandas y matplotlib.

- `grafica_seguridad`: mapa de calor con el número de actualizaciones de seguridad por
  plataforma (familia) y mes, últimos 12 meses (CA5.1). PNG listo para Telegram.
- `tiempo_medio_ios`: días medios entre versiones de iOS, con las fechas de la página de
  seguridad, que tiene años de historial (CA5.2).
- `texto_stats`: el texto de `make estadisticas` (antes, el comando /stats). Solo contadores anónimos (CA1c.5, CA1d.4) y las
  sesiones de Today at Apple por tienda y por tema (CA1b.5).

La gráfica usa la API orientada a objetos de matplotlib (`Figure`, backend Agg, sin
pantalla): no depende del estado global de `pyplot` y funciona fuera del hilo principal.
"""
from __future__ import annotations

import html
import io
import re
from collections import Counter
from datetime import date

import matplotlib

matplotlib.use("Agg")

import pandas as pd  # noqa: E402
from matplotlib.colors import LinearSegmentedColormap, Normalize, to_rgb  # noqa: E402
from matplotlib.figure import Figure  # noqa: E402

from .almacen import Almacen  # noqa: E402
from .modelo import FAMILIAS, PRIORIDADES, emoji, nombre_prioridad  # noqa: E402
from .trazas import MESES, fecha_larga, leer_fecha  # noqa: E402

# Colores: superficie clara, tintas de texto y una rampa secuencial de un solo tono (azul):
# más oscuro = más actualizaciones. Los números van escritos en cada celda.
SUPERFICIE = "#ffffff"
TINTA = "#191919"
TINTA_SECUNDARIA = "#666666"
CELDA_VACIA = "#f3f3f3"
RAMPA_AZUL = ("#b6d5f8", "#9dc8f7", "#84b9f3", "#6aabf1", "#519ced", "#338ced",
              "#257de0", "#2370cd", "#1b64be", "#1757ac", "#0f4a96", "#0e3d7e")

NOMBRES_AC = {
    "ssr": "🟢 Posible Sustitución Rápida",
    "llamada": "📞 Llamada al soporte",
    "reserva": "🔧 Reserva en tienda",
    "reclamacion": "📄 Reclamación por pérdida o robo",
}
NOMBRES_FUENTE = {"seguridad": "seguridad", "versiones": "versiones", "noticias": "noticias",
                  "tiendas": "avisos de tienda"}

_IOS = re.compile(r"^iOS \d")


# ------------------------------------------------------------------ CA5.1: gráfica
def tabla_seguridad(almacen: Almacen, meses: int = 12, hoy: date | None = None) -> pd.DataFrame:
    """Recuento de actualizaciones de seguridad: una fila por familia y una columna por mes."""
    hoy = hoy or date.today()
    columnas = pd.period_range(end=pd.Period(hoy, freq="M"), periods=meses, freq="M")
    filas = almacen.todos("seguridad")
    if not filas:
        return pd.DataFrame(columns=columnas)
    df = pd.DataFrame(filas)[["fecha", "familia"]]
    df["mes"] = pd.to_datetime(df["fecha"].str[:10], errors="coerce").dt.to_period("M")
    df = df[df["mes"].isin(columnas)]
    if df.empty:
        return pd.DataFrame(columns=columnas)
    tabla = pd.crosstab(df["familia"], df["mes"]).reindex(columns=columnas, fill_value=0)
    orden = [f for f in FAMILIAS if f in tabla.index] + [f for f in tabla.index if f not in FAMILIAS]
    return tabla.reindex(index=orden)


def _color_texto(fondo: tuple[float, float, float, float]) -> str:
    r, g, b = to_rgb(fondo)
    return SUPERFICIE if 0.299 * r + 0.587 * g + 0.114 * b < 0.55 else TINTA


def grafica_seguridad(almacen: Almacen, meses: int = 12, hoy: date | None = None) -> bytes | None:
    """PNG con las actualizaciones de seguridad por plataforma y mes (CA5.1). None si no hay datos."""
    hoy = hoy or date.today()
    tabla = tabla_seguridad(almacen, meses, hoy)
    if tabla.empty or int(tabla.to_numpy().sum()) == 0:
        return None
    datos = tabla.to_numpy()
    n_filas, n_cols = datos.shape

    ancho, alto = 8.6, 1.0 + 0.42 * n_filas + 0.5          # pulgadas
    fig = Figure(figsize=(ancho, alto), dpi=160, facecolor=SUPERFICIE)
    fig.subplots_adjust(left=0.95 / ancho, right=1 - 0.65 / ancho, top=1 - 1.0 / alto, bottom=0.5 / alto)
    ax = fig.add_subplot()
    ax.set_facecolor(SUPERFICIE)

    # 0 actualizaciones queda por debajo de la escala: celda gris muy clara.
    rampa = LinearSegmentedColormap.from_list("azul", RAMPA_AZUL).with_extremes(under=CELDA_VACIA)
    normal = Normalize(vmin=1, vmax=max(2, int(datos.max())))
    ax.pcolormesh(datos, cmap=rampa, norm=normal, edgecolors=SUPERFICIE, linewidth=1.5)
    ax.set_xlim(0, n_cols)
    ax.set_ylim(n_filas, 0)                           # la primera familia, arriba

    for i in range(n_filas):
        for j in range(n_cols):
            valor = int(datos[i, j])
            if valor:
                ax.text(j + 0.5, i + 0.5, str(valor), ha="center", va="center", fontsize=9,
                        color=_color_texto(rampa(normal(valor))))
        ax.text(n_cols + 0.3, i + 0.5, str(int(datos[i].sum())), ha="left", va="center",
                fontsize=9, fontweight="bold", color=TINTA, clip_on=False)
    ax.text(n_cols + 0.3, -0.35, "Total", ha="left", va="center", fontsize=8.5,
            color=TINTA_SECUNDARIA, clip_on=False)

    etiquetas_mes = [f"{MESES[p.month - 1]} {p.year % 100:02d}" for p in tabla.columns]
    ax.set_xticks([j + 0.5 for j in range(n_cols)], labels=etiquetas_mes)
    ax.set_yticks([i + 0.5 for i in range(n_filas)], labels=list(tabla.index))
    ax.tick_params(length=0, labelsize=9, pad=6)
    for etiqueta in ax.get_xticklabels():
        etiqueta.set_color(TINTA_SECUNDARIA)
        etiqueta.set_fontsize(8.5)
    for etiqueta in ax.get_yticklabels():
        etiqueta.set_color(TINTA)
    for borde in ax.spines.values():
        borde.set_visible(False)

    total = int(datos.sum())
    fig.text(0.18 / ancho, 1 - 0.28 / alto, "Actualizaciones de seguridad de Apple por plataforma y mes",
             ha="left", va="top", fontsize=12.5, fontweight="bold", color=TINTA)
    fig.text(0.18 / ancho, 1 - 0.62 / alto,
             f"Últimos {meses} meses · {total} actualizaciones · datos hasta el {fecha_larga(hoy)}"
             " · fuente: support.apple.com/100100",
             ha="left", va="top", fontsize=8.5, color=TINTA_SECUNDARIA)

    salida = io.BytesIO()
    fig.savefig(salida, format="png", facecolor=SUPERFICIE)
    return salida.getvalue()


# ---------------------------------------------------------------- CA5.2: iOS
def fechas_ios(almacen: Almacen) -> list[date]:
    """Días distintos en los que salió una versión de iOS (títulos que empiezan por «iOS <número>»)."""
    fechas = {
        leer_fecha(f["fecha"]) for f in almacen.todos("seguridad") if _IOS.match(f.get("titulo") or "")
    }
    fechas.discard(None)
    return sorted(fechas)


def tiempo_medio_ios(almacen: Almacen) -> float | None:
    """Media de días entre dos fechas consecutivas con versión de iOS (CA5.2). None si hay < 2."""
    fechas = fechas_ios(almacen)
    if len(fechas) < 2:
        return None
    intervalos = pd.Series(pd.to_datetime(fechas)).diff().dropna().dt.days
    return float(intervalos.mean())


# ------------------------------------------------------- make estadisticas (texto)
def _decimal(x: float) -> str:
    return f"{x:.1f}".replace(".", ",")


def _nombre_tienda(almacen: Almacen, slug: str) -> str:
    tienda = almacen.tienda(slug)
    return tienda["nombre"] if tienda else slug


def _lista(pares: list[tuple[str, int]], vacio: str) -> list[str]:
    if not pares:
        return [f"<i>{vacio}</i>"]
    return [f"• {html.escape(str(nombre))}: {n}" for nombre, n in pares]


def texto_stats(almacen: Almacen) -> str:
    """Texto HTML de `make estadisticas`: contadores anónimos, sin datos de clientes (CA1c.5, CA1d.4)."""
    lineas = ["📊 <b>Estadísticas de EspecialistaCopiloto</b>"]

    por_fuente = almacen.contar_elementos()
    orden = [f for f in NOMBRES_FUENTE if f in por_fuente] + sorted(set(por_fuente) - set(NOMBRES_FUENTE))
    lineas += ["", "<b>Elementos guardados por fuente</b>"]
    lineas += _lista([(NOMBRES_FUENTE.get(f, f), por_fuente[f]) for f in orden],
                     "todavía no hay elementos: falta la primera recogida")

    por_prioridad = Counter(f["prioridad"] for f in almacen.todos())
    if por_prioridad:
        lineas += ["", "<b>Elementos por prioridad</b>"]
        lineas += [f"• {emoji(p)} {nombre_prioridad(p)}: {por_prioridad[p]}"
                   for p in PRIORIDADES if por_prioridad.get(p)]

    citas = almacen.contadores("cita")
    lineas += ["", f"<b>Guías de cita por tienda</b> (total: {sum(citas.values())})"]
    lineas += _lista([(_nombre_tienda(almacen, slug), n) for slug, n in citas.items()],
                     "todavía no se ha generado ninguna guía")

    ac = almacen.contadores("ac")
    lineas += ["", f"<b>Orientación AppleCare+ por resultado</b> (total: {sum(ac.values())})"]
    lineas += _lista([(NOMBRES_AC.get(tipo, tipo), n) for tipo, n in ac.items()],
                     "todavía no hay orientaciones")

    sesiones = almacen.todas_las_sesiones()
    por_tienda = Counter(s["tienda"] for s in sesiones)
    por_tema = Counter((s.get("tema") or "Sin tema") for s in sesiones)
    lineas += ["", f"<b>Sesiones de Today at Apple</b> (total: {len(sesiones)})"]
    if sesiones:
        lineas.append("Por tienda:")
        lineas += _lista([(_nombre_tienda(almacen, t), n) for t, n in por_tienda.most_common()], "")
        lineas.append("Por tema:")
        lineas += _lista(por_tema.most_common(10), "")
    else:
        lineas.append("<i>todavía no hay sesiones guardadas</i>")

    fechas = fechas_ios(almacen)
    media = tiempo_medio_ios(almacen)
    lineas += ["", "<b>Tiempo medio entre versiones de iOS</b>"]
    if media is None:
        lineas.append("<i>faltan datos: hacen falta al menos dos fechas de la página de seguridad</i>")
    else:
        lineas.append(
            f"{_decimal(media)} días (calculado con {len(fechas)} fechas, del {fecha_larga(fechas[0])}"
            f" al {fecha_larga(fechas[-1])})"
        )

    lineas += ["", "<i>Solo contadores anónimos: el robot no guarda datos de clientes.</i>"]
    return "\n".join(lineas)
