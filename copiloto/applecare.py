"""Orientación AppleCare+ y Servicio de Sustitución Rápida (SPEC R1d, ADR-014).

Tema 4: decisión con reglas condición–acción (árbol de decisión explícito y auditable).
La tabla de reglas de SPEC.md R1d, validada por el ingeniero el 12 dic 2026, está aquí
como DATOS (`REGLAS`), no como `if` dispersos. Las reglas están ordenadas: `evaluar`
aplica la PRIMERA regla que coincide. La regla 8 coincide con todo (regla por defecto),
así que cada combinación tiene exactamente un resultado (CA1d.1).

Flujo sin estado (CA1d.4): las respuestas viajan en el `callback_data` de los botones de
Telegram (64 bytes como máximo). El robot no guarda ninguna respuesta: el bot solo suma 1
al contador del tipo de resultado (`make estadisticas`). El `callback_data` solo lleva códigos de
categoría, nunca datos del cliente:

    ac                          → pregunta 1: ¿el dispositivo tiene AppleCare+?
    ac|c=nosabe                 → QR de checkcoverage.apple.com y otra vez la pregunta 1
    ac|c=si                     → pregunta 2: ¿qué dispositivo?
    ac|c=si|d=iphone            → pregunta 3: ¿qué síntoma?
    ac|c=si|d=iphone|s=bateria  → resultado, con los botones "❓ ¿Por qué?" (acpq|n),
                                  "📅 Guía de cita" (cita, solo si es reserva) y volver a empezar
    acpq|n                      → explicación de la regla n (CA1d.3)

Cobertura en el `callback_data`: si, no, nosabe ("No lo sabe": muestra el QR y repite la
pregunta) y sigue ("Sigue sin saberlo": aplica las reglas como "No" y lo dice).
"""
from __future__ import annotations

import html
from dataclasses import dataclass, field

from .cita import TELEFONO, generar_qr

URL_COBERTURA = "https://checkcoverage.apple.com"
# Decisiones del ingeniero del 13 dic 2026 (SPEC.md v1.1, R1d):
URL_ROBO_PERDIDA = "https://support.apple.com/es-es/iphone/theft-loss-claims"   # sustituye a mysupport.apple.com/theftandloss
URL_BUSCAR = "https://www.icloud.com/find"                                      # localizar, bloquear o borrar
URL_PRECIOS = "https://support.apple.com/es-es/repair"                          # precios oficiales de reparación

FUENTE_APPLECARE = "https://www.apple.com/es/applecare/ (consultada el 11 dic 2026)"
FUENTE_TIENDA = "Criterio de tienda del ingeniero (validado el 12 dic 2026)"
FUENTE_TIENDA_13 = "Criterio de tienda del ingeniero (validado el 13 dic 2026)"

# Respuestas posibles: código → etiqueta. El orden es el de los botones.
COBERTURAS: dict[str, str] = {"si": "Sí", "no": "No"}
DISPOSITIVOS: dict[str, str] = {
    "iphone": "iPhone",
    "ipad": "iPad",
    "watch": "Apple Watch",
    "airpods": "AirPods",
    "mac": "Mac",
    "otro": "Otro",
}
# Lista cerrada de síntomas (SPEC R1d, tabla de reglas). "otro" cae en la regla 7.
SINTOMAS: dict[str, str] = {
    "software": "Software, configuración, cuenta",
    "perdida": "Pérdida o robo",
    "bateria": "Batería por debajo del 80 %",
    "hardware": "Fallo de hardware",
    "dano": "Daño accidental",
    "otro": "Otro",
}
# Ejemplos de la tabla de SPEC.md: ayudan al especialista a elegir la categoría.
EJEMPLOS_SINTOMA: dict[str, str] = {
    "hardware": "no enciende, no carga, cámara, altavoz…",
    "dano": "pantalla, vidrio trasero, líquido",
}

EMOJIS: dict[str, str] = {"ssr": "🟢", "llamada": "📞", "reserva": "🔧", "reclamacion": "📄"}

AVISO_NO_LO_SABE = '⚠️ El cliente no sabe si tiene AppleCare+: el robot aplica las reglas como "No".'

SI_O_NO = frozenset({"si", "no"})


@dataclass(frozen=True)
class Regla:
    """Una fila de la tabla de reglas de SPEC.md R1d.

    En las condiciones, `None` significa "cualquier valor".
    """
    numero: int
    cobertura: frozenset[str] | None
    dispositivos: frozenset[str] | None
    sintomas: frozenset[str] | None
    tipo: str              # ssr | llamada | reserva | reclamacion
    titulo: str            # lo que ve el especialista (texto plano)
    texto: str             # explicación breve (HTML)
    resultado_tabla: str   # columna "Resultado" de SPEC.md, literal (para "¿Por qué?")
    fuente: str
    # Matices de la condición, tal como los dice la tabla de SPEC.md (solo para explicar).
    nota_dispositivo: str = ""
    nota_sintoma: str = ""

    def coincide(self, cobertura: str, dispositivo: str, sintoma: str) -> bool:
        return all(
            permitidos is None or valor in permitidos
            for permitidos, valor in (
                (self.cobertura, cobertura),
                (self.dispositivos, dispositivo),
                (self.sintomas, sintoma),
            )
        )


# ✅ Tabla de reglas validada por el ingeniero (12 dic 2026). El ORDEN importa.
REGLAS: tuple[Regla, ...] = (
    Regla(
        numero=1,
        cobertura=SI_O_NO,
        dispositivos=None,
        sintomas=frozenset({"software"}),
        tipo="llamada",
        titulo=f"Primero, llamada al soporte ({TELEFONO})",
        texto=(
            "El síntoma puede resolverse sin cita (p. ej., software). "
            f"Llama a un técnico especializado: <b>{TELEFONO}</b>."
        ),
        resultado_tabla="📞 Llamada al soporte",
        fuente=FUENTE_TIENDA,
    ),
    Regla(
        numero=2,
        cobertura=frozenset({"si"}),
        dispositivos=frozenset({"iphone"}),
        sintomas=frozenset({"perdida"}),
        tipo="reclamacion",
        titulo="Reclamación por pérdida o robo",
        texto=(
            "<b>Solo si tu AppleCare+ incluye robo y pérdida.</b> "
            f"Presenta la reclamación en {URL_ROBO_PERDIDA} (sin recogida en tienda).\n"
            f"Si tu AppleCare+ no incluye robo y pérdida: llama al soporte, <b>{TELEFONO}</b>, "
            f"y usa Buscar ({URL_BUSCAR}) para bloquear o borrar el dispositivo."
        ),
        resultado_tabla="📄 Reclamación en support.apple.com/es-es/iphone/theft-loss-claims (sin recogida en tienda)",
        fuente=FUENTE_APPLECARE,
        nota_sintoma="solo con cobertura de robo y pérdida",
    ),
    Regla(
        numero=3,
        cobertura=frozenset({"si"}),
        dispositivos=None,
        sintomas=frozenset({"bateria"}),
        tipo="reserva",
        titulo="Reserva: sustitución de batería en tienda sin coste",
        texto="Batería por debajo del 80 % con AppleCare+: sustitución de batería en tienda <b>sin coste</b>.",
        resultado_tabla="🔧 Reserva: sustitución de batería en tienda sin coste",
        fuente=FUENTE_TIENDA,
    ),
    Regla(
        numero=4,
        cobertura=frozenset({"no"}),
        dispositivos=None,
        sintomas=frozenset({"bateria"}),
        tipo="reserva",
        titulo="Reserva: sustitución de batería con coste",
        texto=(
            "Batería por debajo del 80 % sin AppleCare+: sustitución de batería <b>con coste</b>.\n"
            f"Precio oficial: {URL_PRECIOS}"
        ),
        resultado_tabla="🔧 Reserva: sustitución de batería con coste (precio oficial en support.apple.com/es-es/repair)",
        fuente=FUENTE_TIENDA,
    ),
    Regla(
        numero=5,
        cobertura=SI_O_NO,
        dispositivos=None,
        sintomas=frozenset({"hardware"}),
        tipo="reserva",
        titulo="Reserva",
        texto="Un fallo de hardware siempre lleva a una reserva, con o sin AppleCare+.",
        resultado_tabla="🔧 Reserva",
        fuente=FUENTE_TIENDA,
        nota_dispositivo="incluidos Mac y Otro",
    ),
    Regla(
        numero=6,
        cobertura=frozenset({"si"}),
        dispositivos=frozenset({"iphone", "ipad", "watch", "airpods"}),
        sintomas=frozenset({"dano"}),
        tipo="ssr",
        titulo="Posible candidato al Servicio de Sustitución Rápida",
        texto=(
            "Daño accidental con AppleCare+: es un <b>posible</b> candidato. "
            "Apple confirma la elegibilidad tras el diagnóstico.\n"
            "<b>Condiciones públicas:</b>\n"
            "• Sujeto a disponibilidad.\n"
            "• Con cargo por servicio.\n"
            "• El dispositivo original pasa a ser de Apple.\n"
            f"📞 Llama al soporte, <b>{TELEFONO}</b>, para gestionar la sustitución."
        ),
        resultado_tabla="🟢 Posible Sustitución Rápida (con cargo por servicio): llamada al soporte para gestionarla",
        fuente=FUENTE_APPLECARE,
    ),
    Regla(
        numero=7,
        cobertura=SI_O_NO,
        dispositivos=None,
        sintomas=frozenset({"perdida"}),
        tipo="llamada",
        titulo=f"Pérdida o robo: llamada al soporte ({TELEFONO})",
        texto=(
            "En la tienda no hay nada que reparar. "
            f"Llama al soporte: <b>{TELEFONO}</b>.\n"
            f"Usa Buscar ({URL_BUSCAR}) para localizar, bloquear o borrar el dispositivo."
        ),
        resultado_tabla="📞 Llamada al soporte y Buscar (icloud.com/find)",
        fuente=FUENTE_TIENDA_13,
        nota_sintoma="resto de casos: sin AppleCare+, o no es un iPhone",
    ),
    Regla(
        numero=8,
        cobertura=None,
        dispositivos=None,
        sintomas=None,
        tipo="reserva",
        titulo="Reserva",
        texto="Ninguna regla anterior coincide con este caso: se aplica la regla por defecto.",
        resultado_tabla="🔧 Reserva (regla por defecto)",
        fuente=FUENTE_APPLECARE,
    ),
)


@dataclass(frozen=True)
class Resultado:
    """Resultado de la orientación: lo que el especialista explica al cliente."""
    tipo: str      # ssr | llamada | reserva | reclamacion (clave del contador de make estadisticas)
    emoji: str
    titulo: str
    texto: str     # HTML
    regla: int     # número de la regla aplicada (1–8)
    fuente: str


@dataclass
class Paso:
    """Un mensaje del flujo: texto HTML, botones (etiqueta, callback_data) y, si hace falta, un QR."""
    texto: str
    botones: list[list[tuple[str, str]]] = field(default_factory=list)
    qr_png: bytes | None = None
    resultado: Resultado | None = None


# ------------------------------------------------------------------------ decisión
def _sintoma_largo(codigo: str) -> str:
    ejemplos = EJEMPLOS_SINTOMA.get(codigo)
    nombre = SINTOMAS[codigo]
    return f"{nombre} ({ejemplos})" if ejemplos else nombre


def reglas_que_coinciden(cobertura: str, dispositivo: str, sintoma: str) -> list[Regla]:
    """Todas las reglas que coinciden, en orden. `evaluar` usa solo la primera."""
    return [r for r in REGLAS if r.coincide(cobertura, dispositivo, sintoma)]


def evaluar(cobertura: str, dispositivo: str, sintoma: str) -> Resultado:
    """Aplica la tabla de reglas y devuelve el resultado de la PRIMERA regla que coincide.

    `cobertura`: "si", "no" o "nosabe". Con "nosabe" (el cliente sigue sin saberlo), el
    robot aplica las reglas como "no" y lo indica en el texto (SPEC R1d).
    Lanza ValueError si un valor no está en las listas cerradas.
    """
    if cobertura not in (*COBERTURAS, "nosabe"):
        raise ValueError(f"Cobertura desconocida: {cobertura!r}")
    if dispositivo not in DISPOSITIVOS:
        raise ValueError(f"Dispositivo desconocido: {dispositivo!r}")
    if sintoma not in SINTOMAS:
        raise ValueError(f"Síntoma desconocido: {sintoma!r}")
    no_lo_sabe = cobertura == "nosabe"
    regla = reglas_que_coinciden("no" if no_lo_sabe else cobertura, dispositivo, sintoma)[0]
    texto = f"{AVISO_NO_LO_SABE}\n{regla.texto}" if no_lo_sabe else regla.texto
    return Resultado(
        tipo=regla.tipo,
        emoji=EMOJIS[regla.tipo],
        titulo=regla.titulo,
        texto=texto,
        regla=regla.numero,
        fuente=regla.fuente,
    )


def _regla(n: int | str) -> Regla | None:
    """La regla número `n` (1–8), o None si no existe."""
    texto = str(n).strip()
    if not (texto.isascii() and texto.isdigit()):  # "²".isdigit() es True, pero int("²") falla
        return None
    return next((r for r in REGLAS if r.numero == int(texto)), None)


def _lista(permitidos: frozenset[str] | None, etiquetas: dict[str, str]) -> str:
    if permitidos is None:
        return "cualquiera"
    nombres = [etiqueta for codigo, etiqueta in etiquetas.items() if codigo in permitidos]
    return nombres[0] if len(nombres) == 1 else ", ".join(nombres[:-1]) + " o " + nombres[-1]


def _texto_condicion(regla: Regla) -> str:
    if regla.cobertura is None and regla.dispositivos is None and regla.sintomas is None:
        return f"Cualquier otro caso: no coincide ninguna de las reglas 1 a {regla.numero - 1} (regla por defecto)."
    sintomas = {codigo: _sintoma_largo(codigo) for codigo in SINTOMAS}
    dispositivo = _lista(regla.dispositivos, DISPOSITIVOS)
    sintoma = _lista(regla.sintomas, sintomas)
    if regla.nota_dispositivo:
        dispositivo += f" ({regla.nota_dispositivo})"
    if regla.nota_sintoma:
        sintoma += f" ({regla.nota_sintoma})"
    return "\n".join([
        f"• AppleCare+: {_lista(regla.cobertura, COBERTURAS)}",
        f"• Dispositivo: {dispositivo}",
        f"• Síntoma: {sintoma}",
    ])


def explicar_regla(n: int | str) -> str:
    """Explicación de la regla `n` en HTML: condición, resultado y fuente pública (CA1d.3)."""
    regla = _regla(n)
    if regla is None:
        return f"No existe la regla {html.escape(str(n))}. Las reglas van de la 1 a la {len(REGLAS)}."
    return (
        f"❓ <b>¿Por qué? · Regla {regla.numero} de {len(REGLAS)}</b>\n\n"
        f"<b>Condición</b>\n{_texto_condicion(regla)}\n\n"
        f"<b>Resultado</b>\n{regla.resultado_tabla}\n\n"
        f"<b>Fuente</b>\n{html.escape(regla.fuente)}\n\n"
        "<i>Tabla de reglas validada por el ingeniero el 12 y el 13 dic 2026 (SPEC.md R1d). "
        "Las reglas están ordenadas: el robot aplica la primera que coincide.</i>"
    )


# --------------------------------------------------------------- flujo con botones
CABECERA = "🛡️ <b>Orientación AppleCare+</b>"
PREGUNTA_COBERTURA = "<b>1/3 · ¿El dispositivo tiene AppleCare+?</b>"
BOTON_REINICIO = ("🔄 Volver a empezar", "ac")

# Valores válidos de cada respuesta en el callback_data, en el orden de las preguntas.
_RESPUESTAS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("c", ("si", "no", "nosabe", "sigue")),
    ("d", tuple(DISPOSITIVOS)),
    ("s", tuple(SINTOMAS)),
)
_COBERTURA_RESUMEN = {"si": "Sí", "no": "No", "sigue": "no lo sabe"}


def _leer(callback_data: str) -> dict[str, str] | None:
    """'ac|c=si|d=iphone' → {'c': 'si', 'd': 'iphone'}. None si no es válido."""
    partes = callback_data.split("|")
    if partes[0] != "ac" or len(partes) > 1 + len(_RESPUESTAS):
        return None
    respuestas: dict[str, str] = {}
    for (clave, valores), parte in zip(_RESPUESTAS, partes[1:]):
        nombre, igual, valor = parte.partition("=")
        if nombre != clave or not igual or valor not in valores:
            return None
        respuestas[clave] = valor
    if respuestas.get("c") == "nosabe" and len(respuestas) > 1:
        return None  # "No lo sabe" solo muestra el QR: después hay que responder otra vez
    return respuestas


def _resumen(c: str, d: str | None = None, s: str | None = None) -> str:
    """Respuestas dadas hasta ahora (solo categorías, ningún dato personal)."""
    partes = [f"AppleCare+: <b>{_COBERTURA_RESUMEN[c]}</b>"]
    if d:
        partes.append(f"Dispositivo: <b>{DISPOSITIVOS[d]}</b>")
    if s:
        partes.append(f"Síntoma: <b>{_sintoma_largo(s)}</b>")
    return " · ".join(partes)


def inicio() -> Paso:
    """Primer paso: ¿el dispositivo tiene AppleCare+? → Sí / No / No lo sabe."""
    return Paso(
        texto=(
            f"{CABECERA}\n"
            "Haz las preguntas al cliente y pulsa sus respuestas. El robot no guarda las respuestas.\n\n"
            f"{PREGUNTA_COBERTURA}"
        ),
        botones=[[("Sí", "ac|c=si"), ("No", "ac|c=no"), ("No lo sabe", "ac|c=nosabe")]],
    )


def _paso_no_lo_sabe() -> Paso:
    """QR de checkcoverage.apple.com y otra vez la pregunta 1, con "Sigue sin saberlo"."""
    return Paso(
        texto=(
            f"{CABECERA}\n"
            "🔎 <b>Comprobar la cobertura</b>\n"
            f"El cliente escanea el código QR con la cámara y abre {URL_COBERTURA}. "
            "El cliente comprueba la cobertura en su móvil; el robot no pide el número de serie.\n\n"
            f"{PREGUNTA_COBERTURA}"
        ),
        botones=[[("Sí", "ac|c=si"), ("No", "ac|c=no")], [("Sigue sin saberlo", "ac|c=sigue")]],
        qr_png=generar_qr(URL_COBERTURA),
    )


def _paso_dispositivo(c: str) -> Paso:
    botones = [(etiqueta, f"ac|c={c}|d={codigo}") for codigo, etiqueta in DISPOSITIVOS.items()]
    return Paso(
        texto=f"{CABECERA}\n{_resumen(c)}\n\n<b>2/3 · ¿Qué dispositivo?</b>",
        botones=[botones[:3], botones[3:], [BOTON_REINICIO]],
    )


def _paso_sintoma(c: str, d: str) -> Paso:
    lista = "\n".join(f"• {_sintoma_largo(codigo)}" for codigo in SINTOMAS)
    return Paso(
        texto=f"{CABECERA}\n{_resumen(c, d)}\n\n<b>3/3 · ¿Qué síntoma?</b>\n{lista}",
        botones=[[(etiqueta, f"ac|c={c}|d={d}|s={codigo}")] for codigo, etiqueta in SINTOMAS.items()]
        + [[BOTON_REINICIO]],
    )


def _paso_resultado(c: str, d: str, s: str) -> Paso:
    resultado = evaluar("nosabe" if c == "sigue" else c, d, s)
    lineas = [
        CABECERA,
        _resumen(c, d, s),
        "",
        f"{resultado.emoji} <b>{html.escape(resultado.titulo)}</b>",
        resultado.texto,
    ]
    botones = [("❓ ¿Por qué?", f"acpq|{resultado.regla}")]
    if resultado.tipo == "reserva":
        lineas.append('Pulsa "📅 Guía de cita" para mostrar al cliente el código QR y los pasos.')
        botones.append(("📅 Guía de cita", "cita"))
    lineas += ["", f'<i>Regla {resultado.regla} de {len(REGLAS)}. Pulsa "❓ ¿Por qué?" para ver la condición y la fuente.</i>']
    return Paso(texto="\n".join(lineas), botones=[botones, [BOTON_REINICIO]], resultado=resultado)


def siguiente(callback_data: str) -> Paso:
    """Paso que corresponde a un `callback_data` del flujo (función pura, sin estado).

    Un `callback_data` inválido devuelve el paso inicial, sin excepción.
    """
    datos = callback_data.strip() if isinstance(callback_data, str) else ""
    if datos.startswith("acpq|"):
        regla = _regla(datos.removeprefix("acpq|"))
        if regla is None:
            return inicio()
        return Paso(texto=explicar_regla(regla.numero), botones=[[BOTON_REINICIO]])
    respuestas = _leer(datos)
    if not respuestas:
        return inicio()
    c, d, s = respuestas["c"], respuestas.get("d"), respuestas.get("s")
    if c == "nosabe":
        return _paso_no_lo_sabe()
    if d is None:
        return _paso_dispositivo(c)
    if s is None:
        return _paso_sintoma(c, d)
    return _paso_resultado(c, d, s)
