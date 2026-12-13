"""Tests de la atención al cliente: guía de cita (R1c) y orientación AppleCare+ (R1d).

Datos de prueba: las 12 tiendas reales de España (12 dic 2026) con un horario de
ejemplo en el formato de CONTRATOS.md (el horario NO es el real de ninguna tienda).
"""
from __future__ import annotations

import ast
import html
import inspect
import io
import itertools
import re
import sqlite3
import time
from pathlib import Path
from urllib.parse import urlparse

import pytest
import qrcode
from PIL import Image

from copiloto import applecare, cita
from copiloto.applecare import evaluar, explicar_regla, inicio, siguiente
from copiloto.cita import buscar_tienda, generar_qr, texto_guia, texto_horario, texto_tiendas

SPEC = Path(__file__).resolve().parents[2] / "SPEC.md"

# slug | nombre | ciudad | provincia (lista real de apple.com/es/retail/storelist, 12 dic 2026)
TIENDAS_REALES = [
    ("passeigdegracia", "Passeig de Gràcia", "Barcelona", "Barcelona"),
    ("lamaquinista", "La Maquinista", "Barcelona", "Barcelona"),
    ("xanadu", "Xanadú", "Arroyomolinos", "Madrid"),
    ("parquesur", "Parquesur", "Leganés", "Madrid"),
    ("puertadelsol", "Puerta del Sol", "Madrid", "Madrid"),
    ("lavaguada", "La Vaguada", "Madrid", "Madrid"),
    ("granplaza2", "Gran Plaza 2", "Majadahonda", "Madrid"),
    ("nuevacondomina", "Nueva Condomina", "Murcia", "Murcia"),
    ("lacanada", "La Cañada", "Marbella", "Málaga"),
    ("valencia", "Valencia", "Valencia", "Valencia"),
    ("rioshopping", "Río Shopping", "Arroyo de la Encomienda", "Valladolid"),
    ("puertovenecia", "Puerto Venecia", "Zaragoza", "Zaragoza"),
]

# Horario de ejemplo (formato de CONTRATOS.md; no es el horario real).
HORARIO_EJEMPLO = [
    {"dia": d, "fecha": None, "horas": "10:00–22:00", "especial": False}
    for d in ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado")
] + [
    {"dia": "domingo", "fecha": None, "horas": "11:00–21:00", "especial": False},
    {"dia": "24 dic", "fecha": "2026-12-24", "horas": "10:00–18:00", "especial": True},
    {"dia": "25 dic", "fecha": "2026-12-25", "horas": "Cerrado", "especial": True},
]

# Pasos para el cliente, copiados de SPEC.md R1c (sin las marcas de negrita).
PASOS_SPEC = [
    "¿Quieres intentar resolverlo ahora? Llama a un técnico especializado: 900 812 703.",
    "Si necesitas una cita, escanea el código QR con la cámara.",
    "Elige tu dispositivo.",
    'Elige el problema y pulsa "Continuar".',
    'En "Opciones de reparación", elige "Realizar una reserva" y pulsa "Buscar un punto de servicio".',
    "Inicia sesión con tu cuenta de Apple y elige la tienda, el día y la hora.",
]


@pytest.fixture
def tiendas() -> list[dict]:
    return [
        {
            "slug": slug, "nombre": nombre, "ciudad": ciudad, "provincia": provincia,
            "telefono": "", "direccion": "", "url": f"https://www.apple.com/es/retail/{slug}/",
            "horario": [dict(d) for d in HORARIO_EJEMPLO], "actualizado": "2026-12-12T20:00:00+00:00",
        }
        for slug, nombre, ciudad, provincia in TIENDAS_REALES
    ]


# ------------------------------------------------------------------- utilidades
_ETIQUETAS_TELEGRAM = {
    "b", "strong", "i", "em", "u", "ins", "s", "strike", "del", "a", "code", "pre",
    "blockquote", "tg-spoiler", "span",
}
_ETIQUETA = re.compile(r"<(/?)([a-z][a-z-]*)(?:\s[^<>]*)?>")


def html_valido_para_telegram(texto: str) -> bool:
    """Solo etiquetas que admite Telegram, bien cerradas, y sin <, > ni & sueltos."""
    pila: list[str] = []
    for m in _ETIQUETA.finditer(texto):
        cierre, nombre = m.group(1), m.group(2)
        if nombre not in _ETIQUETAS_TELEGRAM:
            return False
        if not cierre:
            pila.append(nombre)
        elif not pila or pila.pop() != nombre:
            return False
    resto = re.sub(r"&(lt|gt|amp|quot);", "", _ETIQUETA.sub("", texto))
    return not pila and not any(c in resto for c in "<>&")


def plano(texto_html: str) -> str:
    """Texto que ve el usuario en Telegram (sin etiquetas ni entidades HTML)."""
    return html.unescape(_ETIQUETA.sub("", texto_html))


def pasos_de_spec() -> list[str]:
    """Los 6 pasos de SPEC.md R1c. Dentro del .zip no hay SPEC.md: usa la copia del test."""
    if not SPEC.exists():
        return PASOS_SPEC
    bloque = SPEC.read_text(encoding="utf-8").split("**Texto para el cliente", 1)[1]
    return [p.replace("**", "") for p in re.findall(r"^[ \t]+\d\. (.+)$", bloque, flags=re.M)[:6]]


def modulos_del_png(png: bytes) -> list[list[bool]]:
    """Lee la imagen del QR módulo a módulo (True = módulo negro), incluido el borde."""
    imagen = Image.open(io.BytesIO(png)).convert("L")
    m = cita.TAMANO_MODULO
    lado = imagen.width // m
    return [[imagen.getpixel((x * m + m // 2, y * m + m // 2)) < 128 for x in range(lado)] for y in range(lado)]


def matriz_esperada(url: str) -> list[list[bool]]:
    """Matriz de un QR que contiene exactamente `url`, con los mismos parámetros."""
    qr = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, border=cita.BORDE_QR)
    qr.add_data(url)
    qr.make(fit=True)
    return qr.get_matrix()


def pulsar(paso: applecare.Paso, etiqueta: str) -> applecare.Paso:
    """Simula que el especialista pulsa el botón con esa etiqueta."""
    datos = next(cb for fila in paso.botones for texto, cb in fila if texto == etiqueta)
    return siguiente(datos)


def etiquetas(paso: applecare.Paso) -> list[str]:
    return [texto for fila in paso.botones for texto, _ in fila]


def recorrer_flujo() -> dict[str, applecare.Paso]:
    """Pulsa TODOS los botones del flujo AppleCare+ desde el inicio (búsqueda en anchura)."""
    pasos: dict[str, applecare.Paso] = {}
    pendientes = ["ac"]
    while pendientes:
        datos = pendientes.pop(0)
        if datos in pasos or datos == "cita":  # "cita" lo atiende el bot (guía de cita)
            continue
        pasos[datos] = siguiente(datos)
        pendientes += [cb for fila in pasos[datos].botones for _, cb in fila]
    return pasos


def oraculo(cobertura: str, dispositivo: str, sintoma: str) -> tuple[int, str]:
    """Lectura independiente de la tabla de SPEC.md R1d (if/elif), para comparar con los datos."""
    c = "no" if cobertura == "nosabe" else cobertura
    if sintoma == "software":
        return 1, "llamada"
    if c == "si" and dispositivo == "iphone" and sintoma == "perdida":
        return 2, "reclamacion"
    if c == "si" and sintoma == "bateria":
        return 3, "reserva"
    if c == "no" and sintoma == "bateria":
        return 4, "reserva"
    if sintoma == "hardware":
        return 5, "reserva"
    if c == "si" and dispositivo in ("iphone", "ipad", "watch", "airpods") and sintoma == "dano":
        return 6, "ssr"
    if sintoma == "perdida":          # regla 7: decisión del ingeniero del 13 dic 2026
        return 7, "llamada"
    return 8, "reserva"


# ============================================================ R1c · guía de cita
@pytest.mark.ca("CA1c.1")
def test_guia_con_pasos_horario_y_qr_en_menos_de_3_s(tiendas):
    t0 = time.perf_counter()
    tienda = buscar_tienda("parquesur", tiendas)
    guia = texto_guia(tienda)
    png = generar_qr(cita.URL_SOPORTE)
    assert time.perf_counter() - t0 < 3

    texto = plano(guia)
    assert "Parquesur" in texto
    esperados = [p.replace("900 812 703", cita.TELEFONO) for p in PASOS_SPEC]
    posiciones = [texto.index(f"{n}. {paso}") for n, paso in enumerate(esperados, start=1)]
    assert posiciones == sorted(posiciones), "los 6 pasos van en el orden de SPEC.md"
    assert "Lunes: 10:00–22:00" in texto and "Domingo: 11:00–21:00" in texto
    assert "24 dic: 10:00–18:00 (horario especial)" in texto
    assert "25 dic: Cerrado (horario especial)" in texto
    assert texto.index("6. ") < texto.index("Horario de Parquesur")
    assert html_valido_para_telegram(guia) and len(guia) <= 4096
    assert len(guia) <= 1024, "con un horario normal, la guía cabe en el pie de una foto"

    imagen = Image.open(io.BytesIO(png))
    imagen.verify()
    assert imagen.format == "PNG" and min(imagen.size) >= 300


@pytest.mark.ca("CA1c.1")
def test_pasos_literales_de_spec():
    """La guía usa el texto validado por el ingeniero: solo cambia el prefijo +34 del teléfono."""
    assert pasos_de_spec() == PASOS_SPEC
    guia = [plano(p) for p in cita.PASOS_CLIENTE]
    assert [p.replace("+34 900 812 703", "900 812 703") for p in guia] == PASOS_SPEC


@pytest.mark.ca("CA1c.1")
def test_guia_con_una_tienda_del_almacen(almacen):
    almacen.guardar_tienda("parquesur", "Parquesur", HORARIO_EJEMPLO, ciudad="Leganés", provincia="Madrid")
    tienda = buscar_tienda("Parquesur", almacen.tiendas())
    assert tienda is not None
    texto = plano(texto_guia(tienda))
    assert "Horario de Parquesur" in texto and "Sábado: 10:00–22:00" in texto


@pytest.mark.ca("CA1c.1")
@pytest.mark.parametrize("horario", [[], None, "no es una lista"])
def test_horario_no_disponible_todavia(horario):
    assert texto_horario(horario) == "Horario no disponible todavía."
    guia = texto_guia({"slug": "parquesur", "nombre": "Parquesur", "horario": horario})
    assert "Horario no disponible todavía." in guia
    assert "Horario no disponible todavía." in texto_guia({"slug": "parquesur", "nombre": "Parquesur"})


@pytest.mark.ca("CA1c.1")
def test_datos_externos_escapados_en_html():
    tienda = {
        "slug": "x<y", "nombre": "A&B <i>", "ciudad": "C>D", "provincia": "Madrid",
        "horario": [{"dia": "<lunes>", "fecha": None, "horas": "10 & 20", "especial": True}],
    }
    for texto in (texto_guia(tienda), texto_tiendas([tienda]), texto_tiendas([tienda], solo_madrid=True)):
        assert html_valido_para_telegram(texto), texto
    assert "A&amp;B &lt;i&gt;" in texto_guia(tienda)


@pytest.mark.ca("CA1c.1", "CA1c.2")
def test_qr_contiene_exactamente_la_url_de_soporte():
    png = generar_qr(cita.URL_SOPORTE)
    assert modulos_del_png(png) == matriz_esperada(cita.URL_SOPORTE)
    assert modulos_del_png(png) != matriz_esperada("https://getsupport.apple.com/")


@pytest.mark.ca("CA1c.2")
def test_qr_abre_una_web_https_sin_app():
    assert cita.URL_SOPORTE == "https://getsupport.apple.com/products"
    url = urlparse(cita.URL_SOPORTE)
    assert url.scheme == "https" and url.netloc == "getsupport.apple.com"
    for app in ("itms", "apps.apple.com", "apple-support", "app-store", "appstore"):
        assert app not in cita.URL_SOPORTE.lower()
    # El QR de "No lo sabe" (R1d) también es una web https.
    assert urlparse(applecare.URL_COBERTURA).scheme == "https"


@pytest.mark.ca("CA1c.3")
@pytest.mark.parametrize("consulta, slug", [
    ("parquesur", "parquesur"), ("PARQUESUR", "parquesur"), ("Apple Parquesur", "parquesur"),
    ("sol", "puertadelsol"), ("Puerta del Sol", "puertadelsol"),
    ("vaguada", "lavaguada"), ("La Vaguada", "lavaguada"),
    ("gran plaza", "granplaza2"), ("Gran Plaza 2", "granplaza2"), ("granplaza2", "granplaza2"),
    ("rio", "rioshopping"), ("Río Shopping", "rioshopping"),
    ("xanadu", "xanadu"), ("XANADÚ", "xanadu"),
    ("cañada", "lacanada"), ("la canada", "lacanada"),
    ("passeig de gracia", "passeigdegracia"), ("Gràcia", "passeigdegracia"),
    ("  la   maquinista ", "lamaquinista"), ("condomina", "nuevacondomina"),
    ("valencia", "valencia"), ("venecia", "puertovenecia"),
])
def test_busqueda_sin_tildes_ni_mayusculas_y_parcial(tiendas, consulta, slug):
    tienda = buscar_tienda(consulta, tiendas)
    assert tienda is not None and tienda["slug"] == slug


@pytest.mark.ca("CA1c.3")
@pytest.mark.parametrize("consulta", ["", "   ", "callao", "tienda inexistente", "madrid", "la", "puert"])
def test_tienda_inexistente_o_ambigua_devuelve_none(tiendas, consulta):
    assert buscar_tienda(consulta, tiendas) is None


@pytest.mark.ca("CA1c.3")
def test_tienda_inexistente_muestra_las_tiendas_validas(tiendas):
    assert buscar_tienda("Apple Callao", tiendas) is None
    lista = texto_tiendas(tiendas)
    assert "Tiendas de España (12)" in plano(lista)
    for slug, nombre, *_ in TIENDAS_REALES:
        assert html.escape(nombre) in lista and f"<code>{slug}</code>" in lista
    assert html_valido_para_telegram(lista)
    assert "todavía" in texto_tiendas([]) and "todavía" in texto_tiendas([], solo_madrid=True)


@pytest.mark.ca("CA1c.3")
def test_lista_agrupada_por_provincia(tiendas):
    lista = texto_tiendas(tiendas)
    bloques = lista.split("\n\n")[1:]
    provincias = [re.match(r"<b>([^<]+)</b>", b).group(1) for b in bloques]
    assert provincias == ["Barcelona", "Madrid", "Málaga", "Murcia", "Valencia", "Valladolid", "Zaragoza"]
    for provincia, bloque in zip(provincias, bloques):
        slugs = re.findall(r"<code>([^<]+)</code>", bloque)
        assert sorted(slugs) == sorted(s for s, _, _, p in TIENDAS_REALES if p == provincia)
    assert "Parquesur (Leganés)" in lista and "Puerta del Sol ·" in lista


@pytest.mark.ca("CA1b.3")
def test_filtro_tiendas_de_madrid_o_de_toda_espana(tiendas):
    madrid = texto_tiendas(tiendas, solo_madrid=True)
    espana = texto_tiendas(tiendas)
    assert "Tiendas de Madrid (5)" in plano(madrid)
    assert "Tiendas de España (12)" in plano(espana)
    for slug, _, _, provincia in TIENDAS_REALES:
        assert (f"<code>{slug}</code>" in madrid) == (provincia == "Madrid")
        assert f"<code>{slug}</code>" in espana


@pytest.mark.ca("CA1c.4")
def test_guia_no_pide_datos_del_cliente(tiendas):
    assert list(inspect.signature(texto_guia).parameters) == ["tienda"], "solo recibe la tienda"
    guia = plano(texto_guia(buscar_tienda("parquesur", tiendas))).lower()
    for dato in ("nombre", "apellido", "correo", "email", "e-mail", "número de serie",
                 "imei", "dni", "tu teléfono", "tu número", "dirección"):
        assert dato not in guia, f"la guía no debe pedir: {dato}"


@pytest.mark.ca("CA1c.6")
def test_primero_la_llamada_al_soporte(tiendas):
    assert cita.TELEFONO == "+34 900 812 703"
    guia = plano(texto_guia(buscar_tienda("parquesur", tiendas)))
    # Con el prefijo +34, Telegram lo reconoce como teléfono y el móvil puede llamar.
    assert re.search(r"\+34 900 812 703", guia)
    telefono = guia.index("900 812 703")
    assert guia.index("1. ") < telefono < guia.index("2. ")
    assert telefono < guia.index("escanea el código QR") < guia.index("Realizar una reserva")


# ====================================================== R1d · AppleCare+ (reglas)
@pytest.mark.ca("CA1d.1")
def test_reglas_ordenadas_y_regla_por_defecto():
    assert [r.numero for r in applecare.REGLAS] == [1, 2, 3, 4, 5, 6, 7, 8]
    ultima = applecare.REGLAS[-1]
    assert (ultima.cobertura, ultima.dispositivos, ultima.sintomas) == (None, None, None)
    assert list(applecare.DISPOSITIVOS) == ["iphone", "ipad", "watch", "airpods", "mac", "otro"]
    assert list(applecare.SINTOMAS) == ["software", "perdida", "bateria", "hardware", "dano", "otro"]


@pytest.mark.ca("CA1d.1")
def test_cada_combinacion_produce_exactamente_un_resultado():
    ganadoras = set()
    combinaciones = list(itertools.product(("si", "no", "nosabe"), applecare.DISPOSITIVOS, applecare.SINTOMAS))
    assert len(combinaciones) == 3 * 6 * 6
    for c, d, s in combinaciones:
        resultado = evaluar(c, d, s)
        assert isinstance(resultado, applecare.Resultado)
        coinciden = applecare.reglas_que_coinciden("no" if c == "nosabe" else c, d, s)
        assert coinciden and coinciden[0].numero == resultado.regla, "gana la primera regla que coincide"
        assert (resultado.regla, resultado.tipo) == oraculo(c, d, s), (c, d, s)
        assert resultado.emoji == applecare.EMOJIS[resultado.tipo]
        assert html_valido_para_telegram(resultado.texto)
        if c == "nosabe":
            assert applecare.AVISO_NO_LO_SABE in resultado.texto
            sin_aviso = evaluar("no", d, s)
            assert (resultado.regla, resultado.tipo) == (sin_aviso.regla, sin_aviso.tipo)
        else:
            assert applecare.AVISO_NO_LO_SABE not in resultado.texto
            ganadoras.add(resultado.regla)
    assert ganadoras == {1, 2, 3, 4, 5, 6, 7, 8}, "ninguna regla queda tapada por otra"


@pytest.mark.ca("CA1d.1")
@pytest.mark.parametrize("c, d, s, tipo, regla, frase", [
    ("si", "iphone", "software", "llamada", 1, "+34 900 812 703"),
    ("no", "mac", "software", "llamada", 1, "puede resolverse sin cita"),
    ("si", "iphone", "perdida", "reclamacion", 2, "support.apple.com/es-es/iphone/theft-loss-claims"),
    ("si", "watch", "bateria", "reserva", 3, "sin coste"),
    ("si", "mac", "bateria", "reserva", 3, "sin coste"),
    ("no", "iphone", "bateria", "reserva", 4, "con coste"),
    ("nosabe", "ipad", "bateria", "reserva", 4, "con coste"),
    ("si", "iphone", "hardware", "reserva", 5, "fallo de hardware"),
    ("no", "mac", "hardware", "reserva", 5, "fallo de hardware"),
    ("si", "otro", "hardware", "reserva", 5, "fallo de hardware"),
    ("si", "ipad", "dano", "ssr", 6, "posible"),
    ("si", "airpods", "dano", "ssr", 6, "posible"),
    ("si", "iphone", "dano", "ssr", 6, "para gestionar la sustitución"),
    ("no", "iphone", "perdida", "llamada", 7, "icloud.com/find"),
    ("si", "ipad", "perdida", "llamada", 7, "+34 900 812 703"),
    ("nosabe", "mac", "perdida", "llamada", 7, "no hay nada que reparar"),
    ("si", "mac", "dano", "reserva", 8, "regla por defecto"),
    ("si", "otro", "dano", "reserva", 8, "regla por defecto"),
    ("no", "iphone", "dano", "reserva", 8, "regla por defecto"),
    ("si", "iphone", "otro", "reserva", 8, "regla por defecto"),
])
def test_resultado_esperado_de_cada_regla(c, d, s, tipo, regla, frase):
    resultado = evaluar(c, d, s)
    assert (resultado.tipo, resultado.regla) == (tipo, regla)
    assert frase.lower() in plano(f"{resultado.titulo}\n{resultado.texto}").lower()


@pytest.mark.ca("CA1d.1")
def test_textos_de_las_reglas_2_3_y_4():
    robo = plano(evaluar("si", "iphone", "perdida").texto)
    assert "Solo si tu AppleCare+ incluye robo y pérdida" in robo
    assert "https://support.apple.com/es-es/iphone/theft-loss-claims" in robo
    assert "no incluye robo y pérdida" in robo and "+34 900 812 703" in robo and "icloud.com/find" in robo
    assert "sin coste" in evaluar("si", "iphone", "bateria").titulo
    assert "con coste" in evaluar("no", "iphone", "bateria").titulo
    assert "https://support.apple.com/es-es/repair" in evaluar("no", "iphone", "bateria").texto
    ssr = plano(evaluar("si", "iphone", "dano").texto)
    assert "+34 900 812 703" in ssr and "para gestionar la sustitución" in ssr


@pytest.mark.ca("CA1d.1")
@pytest.mark.parametrize("c, d, s", [("quizas", "iphone", "software"), ("si", "tostadora", "software"),
                                     ("si", "iphone", "aburrimiento")])
def test_evaluar_rechaza_valores_fuera_de_las_listas(c, d, s):
    with pytest.raises(ValueError):
        evaluar(c, d, s)


# ===================================================== R1d · AppleCare+ (flujo)
@pytest.mark.ca("CA1d.1")
def test_flujo_con_botones_en_el_orden_de_spec():
    paso = inicio()
    assert "¿El dispositivo tiene AppleCare+?" in paso.texto and paso.resultado is None
    assert etiquetas(paso) == ["Sí", "No", "No lo sabe"]
    paso = pulsar(paso, "Sí")
    assert "¿Qué dispositivo?" in paso.texto
    assert etiquetas(paso) == ["iPhone", "iPad", "Apple Watch", "AirPods", "Mac", "Otro", "🔄 Volver a empezar"]
    paso = pulsar(paso, "iPhone")
    assert "¿Qué síntoma?" in paso.texto and "no enciende, no carga, cámara, altavoz" in paso.texto
    paso = pulsar(paso, "Fallo de hardware")
    assert paso.resultado is not None and (paso.resultado.tipo, paso.resultado.regla) == ("reserva", 5)
    assert etiquetas(paso) == ["❓ ¿Por qué?", "📅 Guía de cita", "🔄 Volver a empezar"]
    assert paso.botones == [[("❓ ¿Por qué?", "acpq|5"), ("📅 Guía de cita", "cita")],
                            [("🔄 Volver a empezar", "ac")]]
    assert pulsar(paso, "🔄 Volver a empezar") == inicio()


@pytest.mark.ca("CA1d.1")
def test_no_lo_sabe_muestra_qr_y_repite_la_pregunta():
    paso = pulsar(inicio(), "No lo sabe")
    assert paso.qr_png is not None and Image.open(io.BytesIO(paso.qr_png)).format == "PNG"
    assert modulos_del_png(paso.qr_png) == matriz_esperada("https://checkcoverage.apple.com")
    assert "checkcoverage.apple.com" in paso.texto and "no pide el número de serie" in paso.texto
    assert "¿El dispositivo tiene AppleCare+?" in paso.texto
    assert etiquetas(paso) == ["Sí", "No", "Sigue sin saberlo"]
    assert len(paso.texto) <= 1024, "cabe en el pie de la foto del QR"

    assert "AppleCare+: <b>Sí</b>" in pulsar(paso, "Sí").texto
    sigue = pulsar(paso, "Sigue sin saberlo")
    assert "¿Qué dispositivo?" in sigue.texto and "no lo sabe" in sigue.texto
    final = pulsar(pulsar(sigue, "iPhone"), "Batería por debajo del 80 %")
    assert (final.resultado.tipo, final.resultado.regla) == ("reserva", 4)
    assert 'aplica las reglas como "No"' in plano(final.texto) and "con coste" in final.texto


@pytest.mark.ca("CA1d.1")
@pytest.mark.parametrize("datos", [
    "", "   ", "hola", "ac|", "ac|c=quizas", "ac|d=iphone", "ac|c=si|d=tostadora", "ac|c=si|s=bateria",
    "ac|c=nosabe|d=iphone", "ac|c=si|d=iphone|s=bateria|x=1", "ac|c=si|d=iphone|s=", "ac|c=si|d=iphone|s=dano|",
    "acpq|0", "acpq|9", "acpq|x", "acpq|", "acpq|²", "acpq|-1", "cita", None, 42,
])
def test_callback_data_invalido_devuelve_el_paso_inicial(datos):
    assert siguiente(datos) == inicio()


@pytest.mark.ca("CA1d.1")
def test_recorrido_completo_del_flujo():
    flujo = recorrer_flujo()
    resultados = [p for p in flujo.values() if p.resultado is not None]
    assert len(resultados) == 3 * 6 * 6, "Sí / No / Sigue sin saberlo × 6 dispositivos × 6 síntomas"
    for datos, paso in flujo.items():
        assert html_valido_para_telegram(paso.texto), datos
        assert len(paso.texto) <= 4096
        assert paso.botones, "todos los pasos tienen botones"
        if paso.resultado is not None:
            assert "🔄 Volver a empezar" in etiquetas(paso)
            assert ("📅 Guía de cita" in etiquetas(paso)) == (paso.resultado.tipo == "reserva")


# =========================================================== CA1d.2 · posible
@pytest.mark.ca("CA1d.2")
def test_sustitucion_rapida_siempre_dice_posible_y_las_condiciones():
    ssr = [p for p in recorrer_flujo().values() if p.resultado is not None and p.resultado.tipo == "ssr"]
    assert len(ssr) == 4, "iPhone, iPad, Apple Watch y AirPods con AppleCare+ y daño accidental"
    for paso in ssr:
        for texto in (plano(paso.resultado.texto).lower(), plano(paso.texto).lower()):
            assert "posible" in texto
            assert "sujeto a disponibilidad" in texto
            assert "cargo por servicio" in texto
            assert "el dispositivo original pasa a ser de apple" in texto
            assert "apple confirma la elegibilidad tras el diagnóstico" in texto
        assert paso.resultado.emoji == "🟢"


# ============================================================ CA1d.3 · ¿Por qué?
CONDICIONES_SPEC = {
    1: ["AppleCare+: Sí o No", "Dispositivo: cualquiera", "Software, configuración, cuenta"],
    2: ["AppleCare+: Sí", "Dispositivo: iPhone", "Pérdida o robo (solo con cobertura de robo y pérdida)"],
    3: ["AppleCare+: Sí", "Dispositivo: cualquiera", "Batería por debajo del 80 %"],
    4: ["AppleCare+: No", "Dispositivo: cualquiera", "Batería por debajo del 80 %"],
    5: ["AppleCare+: Sí o No", "cualquiera (incluidos Mac y Otro)", "Fallo de hardware (no enciende"],
    6: ["AppleCare+: Sí", "iPhone, iPad, Apple Watch o AirPods", "Daño accidental (pantalla"],
    7: ["AppleCare+: Sí o No", "Dispositivo: cualquiera", "Pérdida o robo (resto de casos"],
    8: ["Cualquier otro caso", "regla por defecto"],
}
FUENTES_SPEC = {
    1: "Criterio de tienda del ingeniero (validado el 12 dic 2026)",
    2: "https://www.apple.com/es/applecare/ (consultada el 11 dic 2026)",
    3: "Criterio de tienda del ingeniero (validado el 12 dic 2026)",
    4: "Criterio de tienda del ingeniero (validado el 12 dic 2026)",
    5: "Criterio de tienda del ingeniero (validado el 12 dic 2026)",
    6: "https://www.apple.com/es/applecare/ (consultada el 11 dic 2026)",
    7: "Criterio de tienda del ingeniero (validado el 13 dic 2026)",
    8: "https://www.apple.com/es/applecare/ (consultada el 11 dic 2026)",
}
RESULTADOS_SPEC = {
    1: "📞 Llamada al soporte",
    2: "📄 Reclamación en support.apple.com/es-es/iphone/theft-loss-claims (sin recogida en tienda)",
    3: "🔧 Reserva: sustitución de batería en tienda sin coste",
    4: "🔧 Reserva: sustitución de batería con coste (precio oficial en support.apple.com/es-es/repair)",
    5: "🔧 Reserva",
    6: "🟢 Posible Sustitución Rápida (con cargo por servicio): llamada al soporte para gestionarla",
    7: "📞 Llamada al soporte y Buscar (icloud.com/find)",
    8: "🔧 Reserva (regla por defecto)",
}


@pytest.mark.ca("CA1d.3")
@pytest.mark.parametrize("n", range(1, 9))
def test_explicar_regla_muestra_condicion_resultado_y_fuente(n):
    texto_html = explicar_regla(n)
    assert html_valido_para_telegram(texto_html)
    texto = plano(texto_html)
    assert f"Regla {n} de 8" in texto
    condicion = texto.split("Condición", 1)[1].split("Resultado", 1)[0]
    resultado = texto.split("Resultado", 1)[1].split("Fuente", 1)[0]
    fuente = texto.split("Fuente", 1)[1]
    for fragmento in CONDICIONES_SPEC[n]:
        assert fragmento in condicion, fragmento
    assert resultado.strip() == RESULTADOS_SPEC[n]
    assert FUENTES_SPEC[n] in fuente


@pytest.mark.ca("CA1d.3")
def test_boton_por_que_explica_la_regla_aplicada():
    for paso in recorrer_flujo().values():
        if paso.resultado is None:
            continue
        datos = dict((texto, cb) for fila in paso.botones for texto, cb in fila)["❓ ¿Por qué?"]
        assert datos == f"acpq|{paso.resultado.regla}"
        assert siguiente(datos).texto == explicar_regla(paso.resultado.regla)
        assert paso.resultado.fuente == FUENTES_SPEC[paso.resultado.regla]


@pytest.mark.ca("CA1d.3")
@pytest.mark.parametrize("n", [0, 9, -1, "x", "<b>", "²", None])
def test_explicar_regla_inexistente_sin_excepcion(n):
    texto = explicar_regla(n)
    assert "No existe la regla" in texto and html_valido_para_telegram(texto)


# ============================================== CA1d.4 · sin estado ni datos personales
PATRON_CALLBACK = re.compile(
    r"^(ac(\|c=(si|no|nosabe|sigue)(\|d=(iphone|ipad|watch|airpods|mac|otro)"
    r"(\|s=(software|perdida|bateria|hardware|dano|otro))?)?)?|acpq\|[1-8]|cita)$"
)


def _importaciones(modulo) -> set[str]:
    arbol = ast.parse(Path(modulo.__file__).read_text(encoding="utf-8"))
    nombres: set[str] = set()
    for nodo in ast.walk(arbol):
        if isinstance(nodo, ast.Import):
            nombres |= {a.name for a in nodo.names}
        elif isinstance(nodo, ast.ImportFrom):
            base = "." * nodo.level + (nodo.module or "")
            nombres |= {base} | {f"{base}.{a.name}" for a in nodo.names}
    return nombres


@pytest.mark.ca("CA1d.4", "CA1c.4")
def test_flujo_sin_estado_y_sin_acceso_al_almacen(monkeypatch):
    for modulo in (applecare, cita):
        prohibidos = [n for n in _importaciones(modulo)
                      if re.search(r"(^|\.)(almacen|sqlite3|telegram|requests)($|\.)", n)]
        assert not prohibidos, f"{modulo.__name__} no debe importar {prohibidos}"

    def sin_base_de_datos(*args, **kwargs):
        raise AssertionError("el flujo no debe abrir la base de datos")

    monkeypatch.setattr(sqlite3, "connect", sin_base_de_datos)
    reglas_antes = applecare.REGLAS
    primera, segunda = recorrer_flujo(), recorrer_flujo()
    assert primera == segunda, "mismas pulsaciones → mismos pasos: no hay estado oculto"
    assert applecare.REGLAS is reglas_antes


@pytest.mark.ca("CA1d.4")
def test_callback_data_solo_lleva_categorias_y_cabe_en_64_bytes():
    flujo = recorrer_flujo()
    todos = {cb for paso in flujo.values() for fila in paso.botones for _, cb in fila}
    assert todos >= {"ac", "cita", "acpq|1", "acpq|7", "acpq|8"}
    sin_patron = sorted(cb for cb in todos if not PATRON_CALLBACK.match(cb))
    assert not sin_patron, f"callback_data con datos no previstos: {sin_patron}"
    mas_largo = max(todos, key=lambda cb: len(cb.encode("utf-8")))
    assert len(mas_largo.encode("utf-8")) <= 64, mas_largo
    # Cota superior: el código más largo de cada respuesta, aunque la combinación no exista.
    cota = max(
        len(f"ac|c={c}|d={d}|s={s}".encode("utf-8"))
        for c in ("si", "no", "nosabe", "sigue")
        for d in applecare.DISPOSITIVOS
        for s in applecare.SINTOMAS
    )
    assert len(mas_largo.encode("utf-8")) <= cota <= 64
