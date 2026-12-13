"""Textos de los comandos de Telegram (capa de acción, R4).

Funciones puras: reciben el `Almacen` y el texto que escribió el usuario, y devuelven HTML
listo para Telegram (`parse_mode="HTML"`). No saben nada de Telegram: así se prueban y se
cronometran sin red (CA4.1). `bot.py` solo envía lo que devuelven.

Los módulos de decisión (`resumen`, `trazas`, `estadisticas`) y de atención al cliente
(`cita`, `applecare`) se importan dentro de cada función: si uno falla, el resto de
comandos sigue funcionando.
"""
from __future__ import annotations

import html
import re
import unicodedata
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from .almacen import Almacen
from .modelo import FAMILIAS, SIGNIFICADO, emoji, etiqueta, leyenda

ZONA = ZoneInfo("Europe/Madrid")        # hora local de las tiendas de España
LIMITE_MENSAJE = 4096                   # límite de Telegram para un mensaje de texto
LIMITE_PIE = 1024                       # límite de Telegram para el pie de una foto
DIAS_SESIONES = 14                      # CA1b.4: sesiones de los próximos 14 días
PROXIMAS_SESIONES = 5                   # sesiones que muestra /tienda (CA1b.2)
LIMITE_LISTA = 10                       # elementos que muestran /seguridad y /dispositivo

Botones = list[list[tuple[str, str]]]   # filas de (etiqueta, callback_data)

# (comando, argumentos, descripción). Fuente única para /ayuda y para el menú de Telegram.
COMANDOS: tuple[tuple[str, str, str], ...] = (
    ("resumen", "", "Novedades recogidas en las últimas 24 horas"),
    ("seguridad", "", "Últimas actualizaciones de seguridad"),
    ("dispositivo", "<familia>", "Novedades de una familia: iPhone, iPad, Mac…"),
    ("tienda", "<nombre | madrid | españa> [día]", "Horario y sesiones de Today at Apple de una tienda (día: hoy, mañana, 2026-12-20 o 20/12)"),
    ("cita", "<tienda>", "Guía de cita con código QR para el cliente"),
    ("ac", "", "Orientación AppleCare+ y Servicio de Sustitución Rápida"),
    ("cmp", "", "Comparar dos modelos en la web de Apple"),
    ("ayuda", "", "Esta lista de comandos"),
)

SIN_TIENDAS = (
    "🏬 Todavía no tengo las tiendas guardadas. Espera a la primera recogida "
    "(empieza unos segundos después de arrancar) o ejecuta <code>make recoger</code>."
)
PIE_QR_CITA = "📷 Escanea con la cámara para reservar (paso 2).\nhttps://getsupport.apple.com/products"
PIE_QR_COBERTURA = "📷 Escanea este código con la cámara para comprobar la cobertura del dispositivo."
BOTON_APPLECARE: Botones = [[("🛡️ Orientación AppleCare+", "ac")]]
BOTONES_FILTRO_TIENDAS: Botones = [[("📍 Madrid", "tiendas|madrid"), ("🇪🇸 Toda España", "tiendas|espana")]]

# Palabras de /tienda que piden una lista en lugar de una tienda (CA1b.3) → ¿solo Madrid?
FILTROS_TIENDAS: dict[str, bool] = {
    "": False, "espana": False, "toda espana": False, "todas": False, "es": False, "madrid": True,
}
NUMERO_REGLAS_AC = 8                    # tabla de reglas de SPEC.md R1d

_DIAS = ("lun", "mar", "mié", "jue", "vie", "sáb", "dom")
_MESES = ("ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic")
_ALIAS_FAMILIAS = {
    "applewatch": "Watch", "reloj": "Watch", "appletv": "TV", "visionpro": "Vision",
    "applevisionpro": "Vision", "homepod": "Home", "macbook": "Mac", "imac": "Mac", "otro": "Otros",
}
_FECHA_ISO = re.compile(r"(\d{4})-(\d{1,2})-(\d{1,2})")
_FECHA_DM = re.compile(r"(\d{1,2})/(\d{1,2})(?:/(\d{4}|\d{2}))?")
_PARECE_FECHA = re.compile(r"\d{1,4}[/-]\d{1,2}(?:[/-]\d{1,4})?")
_ETIQUETA = re.compile(r"<[^>]+>")
_ENLACE = re.compile(r'<a\s+href="([^"]*)"\s*>(.*?)</a>', re.S)


@dataclass
class GuiaCita:
    """Respuesta de /cita: la guía con su QR, o un texto (lista de tiendas) sin QR."""
    texto: str
    qr_png: bytes | None = None
    slug: str | None = None             # tienda de la guía, para el contador por tienda (CA1c.5)


# ------------------------------------------------------------------ utilidades
def esc(valor: Any) -> str:
    """Escapa un dato externo para el HTML de Telegram."""
    return html.escape(str(valor))


def normalizar(texto: str) -> str:
    """Minúsculas, sin tildes y sin espacios repetidos: 'Toda  España' → 'toda espana'."""
    sin_tildes = unicodedata.normalize("NFKD", texto or "").encode("ascii", "ignore").decode()
    return " ".join(sin_tildes.lower().split())


def largo(texto: str) -> int:
    """Longitud como la cuenta Telegram (unidades UTF-16: un emoji cuenta 2)."""
    return len(texto.encode("utf-16-le")) // 2


def html_a_texto(texto: str, con_enlaces: bool = False) -> str:
    """Quita las etiquetas HTML. Con `con_enlaces`, escribe la URL tras el texto del enlace."""
    if con_enlaces:
        texto = _ENLACE.sub(lambda m: f"{m.group(2)} ({m.group(1)})", texto)
    return html.unescape(_ETIQUETA.sub("", texto))


def cabe_en_pie(texto: str) -> bool:
    """True si el texto cabe como pie de una foto (1024 caracteres visibles)."""
    return largo(html_a_texto(texto)) <= LIMITE_PIE


def trocear(texto: str, limite: int = LIMITE_MENSAJE) -> list[str]:
    """Parte un texto largo en mensajes de como máximo `limite` caracteres.

    Corta entre párrafos (línea en blanco) y, si un párrafo no cabe, entre líneas. Así
    no parte ninguna etiqueta HTML, porque cada línea cierra sus propias etiquetas.
    """
    texto = texto.strip()
    if largo(texto) <= limite:
        return [texto] if texto else []
    trozos: list[str] = []
    actual = ""
    for parrafo in texto.split("\n\n"):
        piezas = [parrafo] if largo(parrafo) <= limite else parrafo.split("\n")
        for i, pieza in enumerate(piezas):
            separador = "\n\n" if i == 0 else "\n"
            candidato = f"{actual}{separador}{pieza}" if actual else pieza
            if largo(candidato) <= limite:
                actual = candidato
                continue
            if actual:
                trozos.append(actual)
            while largo(pieza) > limite:            # una sola línea enorme: corte forzado
                trozos.append(pieza[: limite // 2])
                pieza = pieza[limite // 2:]
            actual = pieza
    if actual:
        trozos.append(actual)
    return [t.strip() for t in trozos if t.strip()]


def _recortar(texto: str, maximo: int) -> str:
    texto = " ".join((texto or "").split())
    return texto if len(texto) <= maximo else texto[: maximo - 1].rstrip() + "…"


def _fecha(d: date) -> str:
    return f"{_DIAS[d.weekday()]} {d.day} {_MESES[d.month - 1]}"


def _fecha_publicada(iso: str) -> str:
    """'2026-12-10' → '10 dic 2026'. Si no es una fecha, la devuelve tal cual."""
    try:
        d = date.fromisoformat((iso or "")[:10])
    except ValueError:
        return esc(iso or "")
    return f"{d.day} {_MESES[d.month - 1]} {d.year}"


def _instante(iso: str) -> datetime | None:
    """ISO de una sesión → instante con la hora local de España (None si no se entiende)."""
    try:
        momento = datetime.fromisoformat(iso)
    except (TypeError, ValueError):
        return None
    if momento.tzinfo is None:
        momento = momento.replace(tzinfo=ZONA)
    return momento.astimezone(ZONA)


def _ahora(ahora: datetime | None) -> datetime:
    return (ahora or datetime.now(ZONA)).astimezone(ZONA)


def _en_filas(botones: list[tuple[str, str]], por_fila: int) -> Botones:
    return [botones[i:i + por_fila] for i in range(0, len(botones), por_fila)]


def _nombre_corto(nombre: str) -> str:
    return nombre[6:] if nombre.lower().startswith("apple ") else nombre


def _linea_elemento(fila: dict[str, Any]) -> str:
    """Una línea de /seguridad o /dispositivo: color con su nombre, título con enlace y fecha."""
    titulo = esc(fila["titulo"])
    if fila.get("url"):
        titulo = f'<a href="{esc(fila["url"])}">{titulo}</a>'
    partes = [f"{esc(etiqueta(fila.get('prioridad', '')))}: {titulo}"]
    if fila.get("fecha"):
        partes.append(_fecha_publicada(fila["fecha"]))
    return " · ".join(partes)


# ------------------------------------------------------------------ ayuda (R4)
def ayuda(desconocido: str | None = None) -> str:
    """Lista de comandos: /start, /ayuda y la respuesta a lo que el robot no entiende (CA4.2)."""
    lineas = []
    if desconocido is not None:
        desconocido = desconocido.strip()
        if desconocido.startswith("/"):
            orden = desconocido.split()[0][:40]
            lineas += [f"🤔 No conozco el comando <code>{esc(orden)}</code>. Estos son mis comandos:", ""]
        else:
            lineas += ["🤔 Solo entiendo comandos. Estos son los que conozco:", ""]
    lineas += [
        "🤖 <b>EspecialistaCopiloto</b>",
        "Vigilo las fuentes públicas de Apple y las tiendas de España, y te aviso de lo que "
        "afecta a tus clientes.",
        "",
    ]
    for comando, argumentos, descripcion in COMANDOS:
        uso = f"/{comando}" + (f" {esc(argumentos)}" if argumentos else "")
        lineas.append(f"{uso} — {esc(descripcion)}")
    lineas += ["", "<b>Qué significa cada color</b>", esc(leyenda()),
               "", "🔔 Te aviso al momento de las alertas 🔴 y 🏬, y cada día te envío un resumen."]
    return "\n".join(lineas)


# ------------------------------------------------------------- novedades (R2, R3)
def resumen(almacen: Almacen) -> str:
    """/resumen: lo recogido en las últimas 24 h, sin marcar nada como enviado."""
    from . import resumen as modulo_resumen
    return modulo_resumen.resumen_bajo_demanda(almacen)


def seguridad(almacen: Almacen, limite: int = LIMITE_LISTA) -> str:
    """/seguridad: últimas actualizaciones de seguridad (prioridad 🔴)."""
    filas = almacen.buscar(prioridad="seguridad", limite=limite)
    if not filas:
        return ("🔴 Todavía no hay actualizaciones de seguridad guardadas. "
                "Espera a la primera recogida o ejecuta <code>make recoger</code>.")
    lineas = [f"🔴 <b>Últimas actualizaciones de seguridad</b> ({len(filas)})", ""]
    lineas += [_linea_elemento(f) for f in filas]
    lineas += ["", f"<i>🔴 Seguridad: {esc(SIGNIFICADO['seguridad'])}.</i>"]
    return "\n".join(lineas)


def normalizar_familia(texto: str) -> str | None:
    """'iphone', 'Apple Watch', 'visión', 'iphone 17'… → familia de `modelo.FAMILIAS` (None si no hay)."""
    palabras = (texto or "").split()
    for candidato in (" ".join(palabras), palabras[0] if palabras else ""):
        clave = normalizar(candidato).replace(" ", "")
        if not clave:
            continue
        for familia in FAMILIAS:
            if clave == familia.lower():
                return familia
        if clave in _ALIAS_FAMILIAS:
            return _ALIAS_FAMILIAS[clave]
    return None


def dispositivo(almacen: Almacen, familia: str, limite: int = LIMITE_LISTA) -> str:
    """/dispositivo <familia>: últimas novedades de una familia de producto (CA2.1)."""
    lista = ", ".join(FAMILIAS)
    if not (familia or "").strip():
        return f"📱 Elige una familia o escribe /dispositivo &lt;familia&gt;.\nFamilias: {lista}."
    canonica = normalizar_familia(familia)
    if canonica is None:
        return f"🤔 No conozco la familia «{esc(familia.strip()[:40])}».\nFamilias: {lista}."
    filas = almacen.buscar(familia=canonica, limite=limite)
    if not filas:
        return f"📱 <b>{canonica}</b>: todavía no hay novedades guardadas."
    lineas = [f"📱 <b>Novedades de {canonica}</b> ({len(filas)})", ""]
    lineas += [_linea_elemento(f) for f in filas]
    return "\n".join(lineas)


def botones_familias() -> Botones:
    return _en_filas([(f, f"fam|{f}") for f in FAMILIAS], 3)


# ------------------------------------------------------------------ tiendas (R1b)
def lista_tiendas(almacen: Almacen, solo_madrid: bool = False) -> str:
    """Lista de tiendas de Madrid o de toda España (CA1b.3)."""
    from . import cita
    tiendas = almacen.tiendas()
    if not tiendas:
        return SIN_TIENDAS
    return (cita.texto_tiendas(tiendas, solo_madrid=solo_madrid)
            + "\n\nEscribe /tienda &lt;nombre&gt; para ver el horario y las sesiones.")


def _buscar_tienda(texto: str, tiendas: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Slug exacto (lo usan los botones) o, si no, la búsqueda por nombre de `cita.buscar_tienda`."""
    from . import cita
    clave = (texto or "").strip().lower()
    exacta = next((t for t in tiendas if t.get("slug") == clave), None)
    return exacta or cita.buscar_tienda(texto, tiendas)


def _no_encontrada(texto: str, tiendas: list[dict[str, Any]]) -> str:
    """CA1c.3: la tienda no existe (o el texto coincide con varias) → lista de tiendas válidas."""
    from . import cita
    return (f"🔍 No encuentro una única tienda para «{esc(texto.strip()[:60])}». "
            "Estas son las tiendas válidas:\n\n" + cita.texto_tiendas(tiendas))


def _proximas_sesiones(almacen: Almacen, slug: str, ahora: datetime, dias: int) -> list[dict[str, Any]]:
    """Sesiones que aún no han terminado y empiezan en los próximos `dias` días."""
    hasta = ahora + timedelta(days=dias)
    resultado = []
    for sesion in almacen.sesiones(slug, limite=500):
        inicio = _instante(sesion["inicio"])
        if inicio is None or inicio >= hasta:
            continue
        fin = _instante(sesion.get("fin") or "") or inicio
        if fin >= ahora:
            resultado.append(sesion)
    return resultado


def _linea_sesion(sesion: dict[str, Any], con_dia: bool, con_descripcion: bool) -> str:
    inicio = _instante(sesion["inicio"])
    hora = f"{inicio:%H:%M}" if inicio else "?"
    cuando = f"{_fecha(inicio.date())} · {hora}" if (con_dia and inicio) else hora
    linea = f"• <b>{cuando}</b> {esc(sesion['titulo'])}"
    if con_descripcion and sesion.get("descripcion"):
        linea += f" — <i>{esc(_recortar(sesion['descripcion'], 90))}</i>"
    return linea


def tienda(almacen: Almacen, texto: str = "", ahora: datetime | None = None) -> str:
    """/tienda <nombre | madrid | españa> [día]: horario y sesiones de Today at Apple.

    Une los antiguos /tienda y /sesiones (decisión del ingeniero, 13 dic 2026):
    sin día muestra el horario y las próximas sesiones; con día (hoy, mañana,
    AAAA-MM-DD o DD/MM) muestra el horario y todas las sesiones de ese día
    (CA1b.2, CA1b.3, CA1b.4).
    """
    from . import cita
    clave = normalizar(texto)
    if clave in FILTROS_TIENDAS:
        return lista_tiendas(almacen, solo_madrid=FILTROS_TIENDAS[clave])
    ahora = _ahora(ahora)
    palabras = (texto or "").split()
    fecha: date | None = None
    if len(palabras) > 1:
        fecha = interpretar_dia(palabras[-1], ahora.date())
        if fecha is not None:
            palabras = palabras[:-1]
        elif _PARECE_FECHA.fullmatch(palabras[-1]):
            return (f"📅 No entiendo el día «{esc(palabras[-1][:20])}». "
                    "Escribe hoy, mañana, AAAA-MM-DD o DD/MM.")
    nombre = " ".join(palabras)
    tiendas = almacen.tiendas()
    if not tiendas:
        return SIN_TIENDAS
    t = _buscar_tienda(nombre, tiendas)
    if t is None:
        return _no_encontrada(nombre, tiendas)

    lineas = [f"🏬 <b>{esc(t['nombre'])}</b>"]
    lugar = ", ".join(esc(x) for x in (t.get("direccion"), t.get("ciudad"), t.get("provincia")) if x)
    if lugar:
        lineas.append(f"📍 {lugar}")
    if t.get("telefono"):
        lineas.append(f"📞 {esc(t['telefono'])}")
    lineas += ["", "🕘 <b>Horario</b>", cita.texto_horario(t.get("horario") or []), ""]

    if fecha is not None:
        filas = almacen.sesiones(t["slug"], dia=fecha.isoformat(), limite=500)
        if not filas:
            lineas.append(f"🎓 No hay sesiones de Today at Apple publicadas para el {_fecha(fecha)}.")
            return "\n".join(lineas)
        lineas.append(f"🎓 <b>Sesiones de Today at Apple · {_fecha(fecha)}</b> ({len(filas)})")
        lineas += [_linea_sesion(s, con_dia=False, con_descripcion=True) for s in filas]
        return "\n".join(lineas)

    sesiones = _proximas_sesiones(almacen, t["slug"], ahora, DIAS_SESIONES)
    if sesiones:
        lineas.append("🎓 <b>Próximas sesiones de Today at Apple</b>")
        lineas += [_linea_sesion(s, con_dia=True, con_descripcion=False) for s in sesiones[:PROXIMAS_SESIONES]]
        lineas.append(f"Para ver un día: /tienda {esc(t['slug'])} mañana · "
                      f"o pulsa el botón para ver las {len(sesiones)} de los próximos {DIAS_SESIONES} días.")
    else:
        lineas.append("🎓 La tienda no publica sesiones de Today at Apple para los próximos días.")
    return "\n".join(lineas)


def botones_tienda(almacen: Almacen, texto: str) -> Botones:
    """Botones de /tienda: Madrid / Toda España en la lista (CA1b.3), o «todas las sesiones»
    en la ficha de una tienda sin día."""
    tiendas = almacen.tiendas()
    if not tiendas:
        return []
    if normalizar(texto) in FILTROS_TIENDAS:
        return BOTONES_FILTRO_TIENDAS
    palabras = (texto or "").split()
    if len(palabras) > 1 and interpretar_dia(palabras[-1], _ahora(None).date()) is not None:
        return []
    t = _buscar_tienda(texto, tiendas)
    if t is None:
        return []
    return [[("🎓 Todas las sesiones (14 días)", f"ses|{t['slug']}")]]


def botones_tiendas(almacen: Almacen, prefijo: str) -> Botones:
    """Un botón por tienda (`<prefijo>|<slug>`), para elegir la tienda sin escribirla."""
    botones = [
        (_nombre_corto(t["nombre"]), f"{prefijo}|{t['slug']}")
        for t in almacen.tiendas()
        if len(f"{prefijo}|{t['slug']}".encode()) <= 64          # límite de callback_data
    ]
    return _en_filas(botones, 2)


# ----------------------------------------------------------------- sesiones (R1b)
def interpretar_dia(texto: str, hoy: date) -> date | None:
    """'hoy', 'mañana', 'AAAA-MM-DD', 'DD/MM' o 'DD/MM/AAAA' → fecha (None si no es un día)."""
    clave = normalizar(texto)
    if clave == "hoy":
        return hoy
    if clave == "manana":
        return hoy + timedelta(days=1)
    try:
        if m := _FECHA_ISO.fullmatch(clave):
            return date(int(m[1]), int(m[2]), int(m[3]))
        if m := _FECHA_DM.fullmatch(clave):
            dia, mes = int(m[1]), int(m[2])
            if m[3]:
                anio = int(m[3]) + (2000 if len(m[3]) == 2 else 0)
                return date(anio, mes, dia)
            fecha = date(hoy.year, mes, dia)
            if (hoy - fecha).days > 180:            # 02/01 escrito en diciembre → enero que viene
                fecha = date(hoy.year + 1, mes, dia)
            return fecha
    except ValueError:                              # 31/02, 2026-13-01…
        return None
    return None


def sesiones(almacen: Almacen, texto: str, dia: str | None = None, ahora: datetime | None = None) -> str:
    """Botón «Todas las sesiones» de /tienda: Today at Apple con hora, título y descripción (CA1b.4).

    Sin día: los próximos 14 días. El día puede ir al final de `texto` o en `dia`.
    """
    ahora = _ahora(ahora)
    palabras = (texto or "").split()
    fecha: date | None = None
    candidato = dia if dia is not None else (palabras[-1] if palabras else None)
    if candidato is not None:
        fecha = interpretar_dia(candidato, ahora.date())
        if fecha is not None and dia is None:
            palabras = palabras[:-1]
        elif fecha is None and (dia is not None or _PARECE_FECHA.fullmatch(candidato)):
            return (f"📅 No entiendo el día «{esc(candidato[:20])}». "
                    "Escribe hoy, mañana, AAAA-MM-DD o DD/MM.")
    nombre = " ".join(palabras)

    tiendas = almacen.tiendas()
    if not tiendas:
        return SIN_TIENDAS
    if not nombre:
        return ("🎓 Indica la tienda: /tienda &lt;tienda&gt; [día].\n"
                "Ejemplos: /tienda parquesur · /tienda sol mañana · /tienda xanadu 20/12")
    t = _buscar_tienda(nombre, tiendas)
    if t is None:
        return _no_encontrada(nombre, tiendas)

    if fecha is not None:
        filas = almacen.sesiones(t["slug"], dia=fecha.isoformat(), limite=500)
        periodo = f"el {_fecha(fecha)}"
    else:
        filas = _proximas_sesiones(almacen, t["slug"], ahora, DIAS_SESIONES)
        periodo = f"los próximos {DIAS_SESIONES} días"
    cabecera = f"🎓 <b>Today at Apple · {esc(t['nombre'])}</b>"
    if not filas:
        return f"{cabecera}\nNo hay sesiones publicadas para {periodo}."

    lineas = [cabecera, f"{len(filas)} sesiones para {periodo}"]
    dia_actual = None
    for sesion in filas:
        inicio = _instante(sesion["inicio"])
        if inicio and inicio.date() != dia_actual:
            dia_actual = inicio.date()
            lineas += ["", f"📅 <b>{_fecha(dia_actual)}</b>"]
        lineas.append(_linea_sesion(sesion, con_dia=False, con_descripcion=True))
    lineas += ["", f'Calendario completo: <a href="https://www.apple.com/es/today/calendar/'
                   f'{esc(t["slug"])}/">apple.com/es/today</a>']
    return "\n".join(lineas)


# ------------------------------------------------------------- guía de cita (R1c)
def cita(almacen: Almacen, texto: str) -> GuiaCita:
    """/cita <tienda>: guía para el cliente con el QR de la web de soporte (CA1c.1–CA1c.4).

    Sin tienda pide una; si la tienda no existe devuelve la lista de tiendas válidas (CA1c.3).
    No pide ni guarda ningún dato del cliente (CA1c.4).
    """
    from . import cita as modulo_cita
    tiendas = almacen.tiendas()
    if not tiendas:
        return GuiaCita(SIN_TIENDAS)
    if not (texto or "").strip():
        return GuiaCita("📅 ¿Para qué tienda es la cita? Pulsa una tienda o escribe /cita &lt;tienda&gt;.")
    t = _buscar_tienda(texto, tiendas)
    if t is None:
        return GuiaCita(_no_encontrada(texto, tiendas))
    qr = modulo_cita.generar_qr(modulo_cita.URL_SOPORTE)
    return GuiaCita(modulo_cita.texto_guia(t), qr, t["slug"])


# --------------------------------------------------------- auditabilidad (R6, R1d)
def porque(almacen: Almacen, arg: str) -> str:
    """Explicación en lenguaje claro: `ac<n>` es la regla n de AppleCare+ (botón «❓ ¿Por qué?»,
    CA1d.3); un número es la traza guardada de un elemento (CA6.1).

    El comando /porque se retiró el 13 dic 2026 (decisión del ingeniero): el bot solo llama a
    esta función con `ac<n>`, desde el botón de AppleCare+. La rama numérica (traza de un
    elemento) ya no tiene comando en Telegram; se conserva para auditar la traza.
    """
    arg = (arg or "").strip()
    uso = (f"❓ Indica un id de elemento o una regla de AppleCare+ (ac1 … ac{NUMERO_REGLAS_AC}).")
    if m := re.fullmatch(r"ac\s*(\d+)", arg, re.I):
        n = int(m[1])
        if not 1 <= n <= NUMERO_REGLAS_AC:
            return f"❓ Las reglas de AppleCare+ van de ac1 a ac{NUMERO_REGLAS_AC}."
        from . import applecare
        return applecare.explicar_regla(n)
    if not arg.isdigit():
        return uso
    fila = almacen.elemento(int(arg))
    if fila is None:
        return (f"🔍 No existe ningún elemento con el id {esc(arg)}. "
                "Los ids aparecen en las alertas, en /seguridad y en /dispositivo.")
    from . import trazas
    return trazas.explicar(fila)


# --------------------------------------------------------------- estadísticas (R5)
# ---------------------------------------------------------- alertas al momento (R1)
def alerta(fila: dict[str, Any]) -> str:
    """Aviso inmediato de una alerta: 🔴 seguridad nueva o 🏬 cambio de horario (CA1b.1)."""
    prioridad = fila.get("prioridad", "")
    lineas = [f"<b>{esc(etiqueta(prioridad))}</b> · <i>{esc(SIGNIFICADO.get(prioridad, ''))}</i>",
              f"<b>{esc(fila['titulo'])}</b>"]
    if fila.get("detalle"):
        lineas.append(esc(_recortar(fila["detalle"], 200)))
    if fila.get("url"):
        lineas.append(f'🔗 <a href="{esc(fila["url"])}">Abrir el enlace</a>')
    return "\n".join(lineas)


def alertas(filas: list[dict[str, Any]]) -> str:
    """Todas las alertas de una recogida en un texto (el bot lo trocea si es largo)."""
    bloques = [alerta(f) for f in filas]
    if len(bloques) > 1:
        bloques.insert(0, f"🚨 <b>{len(bloques)} alertas nuevas</b>")
    return "\n\n".join(bloques)
