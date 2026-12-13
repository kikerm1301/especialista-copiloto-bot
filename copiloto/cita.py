"""Guía de cita en el Genius Bar (SPEC R1c, ADR-013) y listas de tiendas (R1b).

Tema 4: acción del softbot apoyada en datos de percepción. El robot usa las tiendas y
los horarios que recoge de apple.com/es/retail para guiar al cliente.

El robot NO reserva: genera un código QR que abre la web pública de soporte y el cliente
reserva en su propio móvil (ADR-013). Es una web, no una app: funciona en cualquier móvil
con cámara y navegador, sin versión mínima de iOS (CA1c.2).

Privacidad (CA1c.4): ninguna función pide, recibe ni guarda datos del cliente.
Todas las funciones son puras: no usan Telegram, ni la red, ni la base de datos.
"""
from __future__ import annotations

import html
import io
import re
import unicodedata
from typing import Any

import qrcode
from qrcode.constants import ERROR_CORRECT_M

# Web de solicitud de soporte, validada por el ingeniero (CA1c.1, CA1c.2).
URL_SOPORTE = "https://getsupport.apple.com/products"

# Soporte técnico (CA1c.6). Con el prefijo +34, Telegram reconoce el número como teléfono
# y el móvil puede llamar con un toque.
TELEFONO = "+34 900 812 703"

# Texto para el cliente validado por el ingeniero (SPEC.md R1c; orden de los pasos
# corregido con la web real el 12 dic 2026). Copia literal: solo cambia el formato del
# teléfono (+34) para que el móvil lo reconozca. El paso 1 (la llamada) va antes del QR.
PASOS_CLIENTE: tuple[str, ...] = (
    f"¿Quieres intentar resolverlo ahora? Llama a un técnico especializado: <b>{TELEFONO}</b>.",
    "Si necesitas una cita, escanea el código QR con la cámara.",
    "Elige tu dispositivo.",
    'Elige el problema y pulsa <b>"Continuar"</b>.',
    'En "Opciones de reparación", elige <b>"Realizar una reserva"</b> y pulsa '
    '<b>"Buscar un punto de servicio"</b>.',
    "Inicia sesión con tu cuenta de Apple y elige la tienda, el día y la hora.",
)

# Tamaño del QR: módulos de 12 px y un borde de 4 módulos (el mínimo del estándar QR).
# Así el cliente lo escanea bien desde la pantalla del especialista.
TAMANO_MODULO = 12
BORDE_QR = 4

HORARIO_NO_DISPONIBLE = "Horario no disponible todavía."

# Palabras que el especialista puede escribir delante del nombre: "/cita apple parquesur".
_PREFIJOS = ("apple store ", "apple ")


# ----------------------------------------------------------------------- búsqueda
def normalizar(texto: str) -> str:
    """Minúsculas, sin tildes y sin espacios extra: '  Río   Shopping ' → 'rio shopping'."""
    descompuesto = unicodedata.normalize("NFKD", str(texto or ""))
    sin_tildes = "".join(c for c in descompuesto if not unicodedata.combining(c))
    return " ".join(sin_tildes.casefold().split())


def _compacto(texto: str) -> str:
    """Forma para comparar: solo letras y números ('Gran Plaza 2' → 'granplaza2')."""
    return re.sub(r"[^0-9a-z]", "", normalizar(texto))


def _claves(tienda: dict[str, Any]) -> set[str]:
    """Formas compactas del slug y del nombre de una tienda."""
    return {c for c in (_compacto(tienda.get("slug", "")), _compacto(tienda.get("nombre", ""))) if c}


def buscar_tienda(texto: str, tiendas: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Busca una tienda por su slug o por su nombre, sin tildes ni mayúsculas.

    1. Si la consulta es igual al slug o al nombre de una sola tienda, devuelve esa tienda.
    2. Si no, admite partes: 'sol' → Puerta del Sol, 'vaguada' → La Vaguada.
    Devuelve None si no coincide ninguna tienda o si coinciden varias (consulta ambigua).
    En los dos casos, el bot muestra la lista de tiendas válidas (CA1c.3).
    """
    consulta = normalizar(texto)
    for prefijo in _PREFIJOS:
        if consulta.startswith(prefijo):
            consulta = consulta[len(prefijo):]
            break
    consulta = _compacto(consulta)
    if not consulta:
        return None
    exactas = [t for t in tiendas if consulta in _claves(t)]
    if exactas:
        return exactas[0] if len(exactas) == 1 else None
    parciales = [t for t in tiendas if any(consulta in clave for clave in _claves(t))]
    return parciales[0] if len(parciales) == 1 else None


# ----------------------------------------------------------------------------- QR
def generar_qr(url: str) -> bytes:
    """Devuelve un PNG en blanco y negro con el código QR de `url`.

    Nivel de corrección de errores M (15 %): el QR se lee aunque la pantalla tenga reflejos.
    """
    qr = qrcode.QRCode(error_correction=ERROR_CORRECT_M, box_size=TAMANO_MODULO, border=BORDE_QR)
    qr.add_data(url)
    qr.make(fit=True)
    imagen = qr.make_image(fill_color="black", back_color="white")
    salida = io.BytesIO()
    imagen.save(salida, format="PNG")
    return salida.getvalue()


# ------------------------------------------------------------------------- textos
def texto_horario(horario: list[dict[str, Any]] | None) -> str:
    """Horario de una tienda en HTML: una línea por día, en el orden recibido (R1b).

    Formato de cada día (CONTRATOS.md): {"dia", "fecha", "horas", "especial"}.
    Marca los días con horario especial (festivos). Sin datos, dice que no está disponible.
    """
    lineas = []
    for dia in horario or []:
        if not isinstance(dia, dict):
            continue
        nombre = str(dia.get("dia") or dia.get("fecha") or "").strip()
        horas = html.escape(str(dia.get("horas") or "").strip() or "sin datos")
        nombre = html.escape(nombre[:1].upper() + nombre[1:])
        if dia.get("especial"):
            lineas.append(f"⚠️ <b>{nombre}: {horas}</b> (horario especial)")
        else:
            lineas.append(f"{nombre}: {horas}")
    return "\n".join(lineas) if lineas else HORARIO_NO_DISPONIBLE


def texto_guia(tienda: dict[str, Any]) -> str:
    """Guía de cita para el cliente (HTML, CA1c.1).

    Orden: 1) la llamada al soporte técnico, antes del QR (CA1c.6); 2) los pasos para
    reservar con el QR; 3) el horario actual de la tienda (R1b).
    No pide ningún dato del cliente (CA1c.4).
    """
    nombre = html.escape(str(tienda.get("nombre") or tienda.get("slug") or "la tienda"))
    pasos = "\n".join(f"{n}. {paso}" for n, paso in enumerate(PASOS_CLIENTE, start=1))
    return (
        f"📅 <b>Guía de cita en el Genius Bar · {nombre}</b>\n\n"
        f"{pasos}\n\n"
        f"🕒 <b>Horario de {nombre}</b>\n"
        f"{texto_horario(tienda.get('horario'))}"
    )


def _es_de_madrid(tienda: dict[str, Any]) -> bool:
    return "madrid" in normalizar(tienda.get("provincia", ""))


def texto_tiendas(tiendas: list[dict[str, Any]], solo_madrid: bool = False) -> str:
    """Lista de tiendas en HTML, agrupada por provincia (CA1c.3).

    Con `solo_madrid=True`, solo las tiendas de la provincia de Madrid (CA1b.3).
    Cada línea muestra el nombre, la ciudad (si no es la capital de la provincia) y el
    código de la tienda (slug) que aceptan /cita y /tienda.
    """
    elegidas = [t for t in tiendas if not solo_madrid or _es_de_madrid(t)]
    ambito = "Madrid" if solo_madrid else "España"
    if not elegidas:
        return f"No hay tiendas de {ambito} guardadas todavía. Espera a la próxima recogida."

    grupos: dict[str, list[dict[str, Any]]] = {}
    nombres_provincia: dict[str, str] = {}
    for t in elegidas:
        provincia = str(t.get("provincia") or "").strip() or "Sin provincia"
        clave = normalizar(provincia)
        nombres_provincia.setdefault(clave, provincia)
        grupos.setdefault(clave, []).append(t)

    lineas = [f"🏬 <b>Tiendas de {ambito} ({len(elegidas)})</b>"]
    for clave in sorted(grupos):
        lineas += ["", f"<b>{html.escape(nombres_provincia[clave])}</b>"]
        for t in sorted(grupos[clave], key=lambda t: normalizar(t.get("nombre", ""))):
            nombre = html.escape(str(t.get("nombre") or t.get("slug") or ""))
            ciudad = str(t.get("ciudad") or "").strip()
            lugar = f" ({html.escape(ciudad)})" if ciudad and normalizar(ciudad) != clave else ""
            slug = html.escape(str(t.get("slug") or ""))
            lineas.append(f"• {nombre}{lugar} · <code>{slug}</code>")
    return "\n".join(lineas)
