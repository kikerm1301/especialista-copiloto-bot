"""Tests de la percepción (R1, R1b): las 5 fuentes de datos, sin internet.

Usan páginas reales guardadas en tests/fixtures/ (descargadas el 12 dic 2026) y
`ClienteFalso`, que sirve esas páginas en lugar de descargarlas. Los tests marcados
con `@pytest.mark.red` hacen la recogida real y solo se ejecutan con `--red`.
"""
from __future__ import annotations

import json
import re
from datetime import date, datetime

import pytest
import requests

from copiloto.fuentes import noticias, seguridad, sesiones, tiendas, versiones
from copiloto.fuentes.base import Elemento
from copiloto.fuentes.http import ClienteHTTP
from copiloto.fuentes.noticias import FuenteNoticias
from copiloto.fuentes.seguridad import FuenteSeguridad
from copiloto.fuentes.sesiones import FuenteSesiones
from copiloto.fuentes.tiendas import FuenteTiendas
from copiloto.fuentes.versiones import FuenteVersiones
from tests.falsos import ClienteFalso

FECHA = re.compile(r"\d{4}-\d{2}-\d{2}")
INSTANTE = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}[+-]\d{2}:\d{2}")
HORAS = re.compile(r"\d{2}:\d{2}–\d{2}:\d{2}(, \d{2}:\d{2}–\d{2}:\d{2})*|Cerrado")
MADRID = {"xanadu", "parquesur", "puertadelsol", "lavaguada", "granplaza2"}
CLAVES_TIENDA = {"slug", "nombre", "ciudad", "provincia", "telefono", "direccion", "horario"}
CLAVES_SESION = {"tienda", "inicio", "fin", "titulo", "descripcion", "tema"}


def comprobar_elementos(elementos: list[Elemento], fuente: str) -> None:
    """Comprobaciones comunes del contrato de percepción."""
    assert elementos, "la fuente no devolvió ningún elemento"
    ids = [e.id_externo for e in elementos]
    assert len(ids) == len(set(ids)), "hay ids repetidos dentro de una misma recogida"
    for e in elementos:
        assert isinstance(e, Elemento) and e.fuente == fuente
        assert e.id_externo and e.titulo and e.titulo == e.titulo.strip()
        if e.fecha:
            datetime.fromisoformat(e.fecha)   # fecha ISO válida
        # el almacén guarda `datos` como JSON: debe volver igual
        assert json.loads(json.dumps(e.datos, ensure_ascii=False)) == e.datos


def ids(elementos: list[Elemento]) -> list[str]:
    return [e.id_externo for e in elementos]


def test_nombres_de_las_fuentes_y_cliente_por_defecto():
    fuentes = (FuenteSeguridad, FuenteVersiones, FuenteNoticias, FuenteTiendas, FuenteSesiones)
    assert [f.nombre for f in fuentes] == ["seguridad", "versiones", "noticias", "tiendas", "sesiones"]
    assert all(isinstance(f().cliente, ClienteHTTP) for f in fuentes)   # sin cliente, crea uno


# ===================================================================== seguridad
@pytest.mark.ca("CA1.1")
def test_seguridad_ids_estables_y_sin_duplicados(leer_fixture):
    html = leer_fixture("seguridad_100100.html")
    primera, segunda = seguridad.parsear(html), seguridad.parsear(html)
    comprobar_elementos(primera, "seguridad")
    assert len(primera) == 345
    assert ids(primera) == ids(segunda)   # la misma página da los mismos ids
    # Dos filas comparten aviso (misma URL): la URL no sirve como id, `titulo|fecha` sí.
    ios = [e for e in primera if e.titulo == "iOS 18.7.7 and iPadOS 18.7.7"]
    assert len(ios) == 2 and ios[0].url == ios[1].url and ios[0].id_externo != ios[1].id_externo


def test_seguridad_campos_del_contrato(leer_fixture):
    elementos = seguridad.parsear(leer_fixture("seguridad_100100.html"))
    for e in elementos:
        assert FECHA.fullmatch(e.fecha)
        assert e.detalle.startswith("Disponible para: ")
        assert e.url == "" or e.url.startswith("https://support.apple.com/")
        assert e.id_externo == f"{e.titulo}|{e.fecha}"
    tvos = next(e for e in elementos if e.titulo == "tvOS 27.2.1")
    assert tvos.url == "https://support.apple.com/en-us/149721"
    assert tvos.fecha == "2026-11-13"
    assert tvos.detalle == "Disponible para: Apple TV 4K 2nd generation and later"
    # Fila sin enlace: la nota no se mezcla con el nombre
    primera = elementos[0]
    assert (primera.titulo, primera.url, primera.fecha) == ("HomeView Software Version 27.3", "", "2026-12-10")
    assert primera.datos["nota"] == "Details coming soon"


@pytest.mark.parametrize("texto, esperada", [
    ("10 Dec 2026", "2026-12-10"),
    ("1 Sept 2025", "2025-09-01"),
    ("December 10, 2026", "2026-12-10"),
    ("2026-12-10", "2026-12-10"),
])
def test_seguridad_fecha_iso(texto, esperada):
    assert seguridad.fecha_iso(texto) == esperada


@pytest.mark.parametrize("texto", ["pronto", "31 Feb 2026", "10 Foo 2026"])
def test_seguridad_fecha_no_valida(texto):
    with pytest.raises(ValueError):
        seguridad.fecha_iso(texto)


def test_seguridad_fila_ilegible_no_tumba_la_tabla(caplog):
    html = """<table>
      <tr><th>Name and information link</th><th>Available for</th><th>Release date</th></tr>
      <tr><td><a href="/en-us/1">iOS 1.0</a></td><td>iPhone</td><td>10 Dec 2026</td></tr>
      <tr><td>iOS 2.0</td><td>iPhone</td><td>fecha rota</td></tr>
    </table>"""
    elementos = seguridad.parsear(html)
    assert [(e.titulo, e.url) for e in elementos] == [("iOS 1.0", "https://support.apple.com/en-us/1")]
    assert "fila ignorada" in caplog.text


def test_seguridad_pagina_sin_tabla_lanza_error():
    with pytest.raises(ValueError):
        seguridad.parsear("<html><body>Página en mantenimiento</body></html>")


def test_seguridad_recoger_con_cliente_falso(leer_fixture):
    cliente = ClienteFalso({seguridad.URL: leer_fixture("seguridad_100100.html")})
    elementos = FuenteSeguridad(cliente).recoger()
    assert len(elementos) == 345
    assert cliente.pedidas == [seguridad.URL]


# ===================================================================== versiones
@pytest.mark.ca("CA1.1")
def test_versiones_ids_estables_y_sin_duplicados(leer_fixture):
    texto = leer_fixture("versiones_releases.rss")
    primera, segunda = versiones.parsear(texto), versiones.parsear(texto)
    comprobar_elementos(primera, "versiones")
    assert len(primera) == 283
    assert ids(primera) == ids(segunda)


def test_versiones_campos_del_contrato(leer_fixture):
    elementos = versiones.parsear(leer_fixture("versiones_releases.rss"))
    for e in elementos:
        assert FECHA.fullmatch(e.fecha)
        assert e.url.startswith("https://developer.apple.com/news/releases/")
        assert e.id_externo == e.url   # en este feed, guid = enlace
        assert "<" not in e.detalle and len(e.detalle) <= 300
        assert all(enlace["url"].startswith(("https://", "http://")) for enlace in e.datos["enlaces"])   # absolutas
    rc = next(e for e in elementos if e.titulo == "iOS 27.3 RC (24C65)")
    assert rc.fecha == "2026-12-07"
    assert rc.datos["publicado"] == "2026-12-07T10:00:00-08:00"   # hora del feed (PST)
    assert rc.detalle == "View downloads · View release notes"


def test_versiones_entrada_sin_fecha_se_salta(caplog):
    rss = """<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel><title>Releases</title>
      <item><title>iOS 1.0 (1A1)</title><link>https://developer.apple.com/news/releases/a/</link>
        <guid>https://developer.apple.com/news/releases/a/</guid><pubDate>Mon, 07 Dec 2026 10:00:00 PST</pubDate></item>
      <item><title>iOS 2.0 (2A2)</title><link>https://developer.apple.com/news/releases/b/</link></item>
    </channel></rss>"""
    elementos = versiones.parsear(rss)
    assert [e.titulo for e in elementos] == ["iOS 1.0 (1A1)"]
    assert "entrada ignorada" in caplog.text


def test_versiones_texto_que_no_es_un_feed_lanza_error():
    with pytest.raises(ValueError):
        versiones.parsear("<html><body>Error 503</body></html>")


def test_versiones_recoger_con_cliente_falso(leer_fixture):
    cliente = ClienteFalso({versiones.URL: leer_fixture("versiones_releases.rss")})
    assert len(FuenteVersiones(cliente).recoger()) == 283
    assert cliente.pedidas == [versiones.URL]


# ====================================================================== noticias
@pytest.mark.ca("CA1.1")
def test_noticias_ids_estables_y_sin_duplicados(leer_fixture):
    texto = leer_fixture("noticias_newsroom.rss")
    primera, segunda = noticias.parsear(texto), noticias.parsear(texto)
    comprobar_elementos(primera, "noticias")
    assert len(primera) == 20
    assert ids(primera) == ids(segunda)


def test_noticias_campos_del_contrato(leer_fixture):
    elementos = noticias.parsear(leer_fixture("noticias_newsroom.rss"))
    for e in elementos:
        assert FECHA.fullmatch(e.fecha)
        assert e.url.startswith("https://www.apple.com/newsroom/")
        assert e.detalle and "<" not in e.detalle and len(e.detalle) <= noticias.MAX_DETALLE
    primera = elementos[0]
    assert primera.titulo == "Apple Arcade unwraps a festive holiday surprise for Sneaky Sasquatch"
    assert primera.fecha == "2026-12-08"
    assert primera.datos["categoria"] == "UPDATE"


def test_noticias_detalle_sin_html_y_breve():
    largo = "palabra " * 100
    atom = f"""<?xml version="1.0" encoding="UTF-8"?><feed xmlns="http://www.w3.org/2005/Atom"><title>Newsroom</title>
      <entry><id>https://www.apple.com/newsroom/a/</id><title>Con HTML</title>
        <link href="https://www.apple.com/newsroom/a/"/><updated>2026-12-08T14:59:21.694Z</updated>
        <content type="html">&lt;p&gt;Texto con &lt;b&gt;negrita&lt;/b&gt; &amp;amp; más.&lt;/p&gt;</content></entry>
      <entry><id>https://www.apple.com/newsroom/b/</id><title>Larga</title>
        <link href="https://www.apple.com/newsroom/b/"/><updated>2026-12-09T10:00:00Z</updated>
        <content type="text">{largo}</content></entry>
    </feed>"""
    con_html, larga = noticias.parsear(atom)
    assert con_html.detalle == "Texto con negrita & más."
    assert len(larga.detalle) <= noticias.MAX_DETALLE and larga.detalle.endswith("…")


def test_noticias_recoger_con_cliente_falso(leer_fixture):
    cliente = ClienteFalso({noticias.URL: leer_fixture("noticias_newsroom.rss")})
    assert len(FuenteNoticias(cliente).recoger()) == 20
    assert cliente.pedidas == [noticias.URL]


# ======================================================================= tiendas
def test_tiendas_lista_de_espana(leer_fixture):
    lista = tiendas.parsear_lista(leer_fixture("tiendas_storelist.html"))
    assert len(lista) == 12
    assert {t["slug"] for t in lista if t["provincia"] == "Madrid"} == MADRID
    for t in lista:
        assert all(t[clave] for clave in ("slug", "nombre", "ciudad", "provincia", "telefono", "direccion"))
        assert t["url"] == f"https://www.apple.com/es/retail/{t['slug']}/"
    assert next(t for t in lista if t["slug"] == "parquesur") == {
        "slug": "parquesur", "nombre": "Parquesur", "ciudad": "Leganés", "provincia": "Madrid",
        "telefono": "916 445 100", "url": "https://www.apple.com/es/retail/parquesur/",
        "direccion": "Centro Comercial Parquesur, Avenida Gran Bretaña s/n, 28916 Leganés",
    }


@pytest.mark.ca("CA1.1")
def test_tiendas_ids_estables_y_sin_duplicados(leer_fixture):
    texto = leer_fixture("tiendas_storelist.html")
    paginas = {"parquesur": leer_fixture("tienda_parquesur.html"), "valencia": leer_fixture("tienda_valencia.html")}
    primera, segunda = tiendas.parsear(texto, paginas), tiendas.parsear(texto, paginas)
    comprobar_elementos(primera, "tiendas")
    assert ids(primera) == ids(segunda) == ["parquesur", "valencia"]
    assert [e.datos for e in primera] == [e.datos for e in segunda]
    for e in primera:
        assert set(e.datos) == CLAVES_TIENDA   # solo las claves del contrato (las del almacén)
        assert e.titulo == e.datos["nombre"] and e.url == f"https://www.apple.com/es/retail/{e.id_externo}/"
    assert len(tiendas.parsear(texto)) == 12   # sin páginas: solo la lista


def test_tiendas_horario_con_la_estructura_del_contrato(leer_fixture):
    horario = tiendas.parsear_horario(leer_fixture("tienda_parquesur.html"))
    for fila in horario:
        assert set(fila) == {"dia", "fecha", "horas", "especial"}
        assert HORAS.fullmatch(fila["horas"]), fila
    semana, especiales = horario[:7], horario[7:]
    assert [f["dia"] for f in semana] == ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
    assert all(f["fecha"] is None and f["especial"] is False for f in semana)
    assert especiales and all(f["especial"] is True and FECHA.fullmatch(f["fecha"]) for f in especiales)
    assert [f["fecha"] for f in especiales] == sorted(f["fecha"] for f in especiales)
    horas = {f["dia"]: f["horas"] for f in horario}
    assert horas["lunes"] == "10:00–22:00" and horas["domingo"] == "11:00–21:00"
    assert horas["24 dic"] == "10:00–18:00" and horas["25 dic"] == "Cerrado" and horas["6 ene"] == "Cerrado"
    assert especiales[0] == {"dia": "13 dic", "fecha": "2026-12-13", "horas": "10:00–21:00", "especial": True}


def test_tiendas_horario_determinista(leer_fixture):
    html = leer_fixture("tienda_parquesur.html")
    horario = tiendas.parsear_horario(html)
    assert tiendas.parsear_horario(html) == horario
    # Se compara con el horario guardado en SQLite como JSON: debe volver idéntico.
    assert json.loads(json.dumps(horario, ensure_ascii=False)) == horario
    # Apple publica los días de la semana en distinto orden según la tienda: no influye.
    desordenado = html.replace('["Saturday","Monday","Tuesday","Wednesday","Thursday","Friday"]',
                               '["Friday","Thursday","Wednesday","Tuesday","Monday","Saturday"]')
    assert desordenado != html
    assert tiendas.parsear_horario(desordenado) == horario


def test_tiendas_un_cambio_de_horario_cambia_solo_ese_dia(leer_fixture):
    html = leer_fixture("tienda_parquesur.html")
    cambiado = html.replace('"opens":"10:00:00","closes":"18:00:00","validFrom":"2026-12-24"',
                            '"opens":"10:00:00","closes":"15:00:00","validFrom":"2026-12-24"')
    antes, despues = tiendas.parsear_horario(html), tiendas.parsear_horario(cambiado)
    assert [(a, d) for a, d in zip(antes, despues) if a != d] == [(
        {"dia": "24 dic", "fecha": "2026-12-24", "horas": "10:00–18:00", "especial": True},
        {"dia": "24 dic", "fecha": "2026-12-24", "horas": "10:00–15:00", "especial": True},
    )]


def test_tiendas_horario_con_domingo_cerrado(leer_fixture):
    horario = tiendas.parsear_horario(leer_fixture("tienda_valencia.html"))
    assert horario[6] == {"dia": "domingo", "fecha": None, "horas": "Cerrado", "especial": False}
    especiales = {f["fecha"]: f["horas"] for f in horario if f["especial"]}
    assert especiales["2026-12-13"] == "11:00–20:00"   # domingo de apertura
    assert especiales["2027-01-06"] == "Cerrado"


def test_tiendas_horario_de_respaldo_en_next_data(leer_fixture):
    """Sin el JSON-LD de schema.org, el horario sale de __NEXT_DATA__ y es el mismo."""
    for nombre in ("tienda_parquesur.html", "tienda_valencia.html"):
        html = leer_fixture(nombre)
        sin_ld = re.sub(r'<script type="application/ld\+json".*?</script>', "", html, flags=re.S)
        assert "openingHoursSpecification" not in sin_ld
        assert tiendas.parsear_horario(sin_ld) == tiendas.parsear_horario(html)


def test_tiendas_horario_sin_dias_especiales_pasados(leer_fixture):
    html = leer_fixture("tienda_parquesur.html")
    completo = tiendas.parsear_horario(html)
    desde_21 = tiendas.parsear_horario(html, desde=date(2026, 12, 21))
    assert desde_21[:7] == completo[:7]   # la semana tipo no cambia
    assert [f["fecha"] for f in desde_21[7:]] == [f["fecha"] for f in completo[7:] if f["fecha"] >= "2026-12-21"]


def test_tiendas_dia_especial_ilegible_no_tumba_el_horario(caplog):
    negocio = {
        "@type": "LocalBusiness",
        "openingHoursSpecification": [
            {"dayOfWeek": ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"],
             "opens": "10:00:00", "closes": "22:00:00"},
        ],
        "specialOpeningHoursSpecification": [
            {"dayOfWeek": ["Thursday"], "opens": "10:00:00", "closes": "18:00:00",
             "validFrom": "2026-12-24", "validThrough": "2026-12-24"},
            {"validFrom": "pronto"},
        ],
    }
    html = f'<html><script type="application/ld+json">{json.dumps(negocio)}</script></html>'
    horario = tiendas.parsear_horario(html)
    assert len(horario) == 8
    assert horario[6]["horas"] == "Cerrado"   # día que no publica: cerrado (criterio de schema.org)
    assert horario[7] == {"dia": "24 dic", "fecha": "2026-12-24", "horas": "10:00–18:00", "especial": True}
    assert "día especial ignorado" in caplog.text


def test_tiendas_pagina_sin_horario_lanza_error():
    with pytest.raises(ValueError):
        tiendas.parsear_horario("<html><body>Sin datos</body></html>")


def _web_de_tiendas(leer_fixture) -> dict[str, str | Exception]:
    """Storelist + páginas de Parquesur y Valencia. Las otras 10 tiendas responden 404."""
    return {
        tiendas.URL_LISTA: leer_fixture("tiendas_storelist.html"),
        tiendas.url_tienda("parquesur"): leer_fixture("tienda_parquesur.html"),
        tiendas.url_tienda("valencia"): leer_fixture("tienda_valencia.html"),
    }


@pytest.mark.ca("CA1.2")
def test_tiendas_una_tienda_que_falla_no_tumba_las_demas(leer_fixture, caplog):
    web = _web_de_tiendas(leer_fixture)
    web[tiendas.url_tienda("xanadu")] = requests.ConnectionError("sin conexión")   # falla la red
    web[tiendas.url_tienda("puertadelsol")] = "<html><body>Página nueva</body></html>"   # sin horario
    cliente = ClienteFalso(web)
    fuente = FuenteTiendas(cliente)
    elementos = fuente.recoger()
    assert ids(elementos) == ["parquesur", "valencia"]
    assert len(cliente.pedidas) == 13   # la lista y las 12 tiendas: lo intenta con todas
    assert len(fuente.fallos) == 10
    assert "ConnectionError" in fuente.fallos["xanadu"]
    assert fuente.fallos["puertadelsol"] == "la página no tiene un horario legible"
    assert "xanadu" in caplog.text and "puertadelsol" in caplog.text   # registrado en el log
    for e in elementos:
        assert set(e.datos) == CLAVES_TIENDA
        assert [f["dia"] for f in e.datos["horario"][:7]] == list(tiendas.DIAS)


@pytest.mark.ca("CA1.2")
def test_tiendas_si_fallan_todas_lanza_excepcion(leer_fixture):
    cliente = ClienteFalso({tiendas.URL_LISTA: leer_fixture("tiendas_storelist.html")})
    with pytest.raises(RuntimeError, match="todas"):
        FuenteTiendas(cliente).recoger()
    assert len(cliente.pedidas) == 13


def test_tiendas_sin_lista_falla_la_fuente():
    with pytest.raises(requests.HTTPError):
        FuenteTiendas(ClienteFalso({})).recoger()


# ====================================================================== sesiones
@pytest.mark.ca("CA1.1")
def test_sesiones_ids_estables_y_sin_duplicados(leer_fixture):
    html = leer_fixture("calendario_parquesur.html")
    primera, segunda = sesiones.parsear(html, "parquesur"), sesiones.parsear(html, "parquesur")
    comprobar_elementos(primera, "sesiones")
    assert len(primera) == 31
    assert ids(primera) == ids(segunda)
    assert all(re.fullmatch(r"parquesur:\d+", i) for i in ids(primera))


def test_sesiones_campos_del_contrato(leer_fixture):
    elementos = sesiones.parsear(leer_fixture("calendario_parquesur.html"), "parquesur")
    for e in elementos:
        assert set(e.datos) == CLAVES_SESION
        assert e.datos["tienda"] == "parquesur" and e.datos["titulo"] == e.titulo
        assert INSTANTE.fullmatch(e.fecha) and e.fecha == e.datos["inicio"]
        assert INSTANTE.fullmatch(e.datos["fin"]) and e.datos["fin"] > e.datos["inicio"]
        assert e.detalle and len(e.detalle) <= sesiones.MAX_DETALLE
        assert e.url.startswith("https://www.apple.com/es/today/event/") and e.url.endswith("/?sn=R436")
        assert e.datos["tema"]
    fechas = [e.fecha for e in elementos]
    assert fechas == sorted(fechas)   # por hora de inicio
    assert "2026-12-12" <= fechas[0][:10] and fechas[-1][:10] <= "2026-12-25"   # 14 días
    mac = next(e for e in elementos if e.id_externo == "parquesur:7528721422471233536")
    assert mac.titulo == "Para empezar: Mac"
    assert (mac.datos["inicio"], mac.datos["fin"]) == ("2026-12-13T10:30:00+01:00", "2026-12-13T11:30:00+01:00")
    assert mac.url == "https://www.apple.com/es/today/event/get-started-mac/7528721422471233536/?sn=R436"
    assert mac.datos["tema"] == "Productos"
    foto = next(e for e in elementos if e.titulo == "Taller: Haz mejores fotos con el iPhone")
    assert foto.datos["tema"] == "Fotografía"


def test_sesiones_regla_del_tema():
    assert sesiones.elegir_tema([("daily-sessions", "Sesiones diarias"), ("business-audience", "Empresas"),
                                 ("photography-audience", "Fotografía")]) == "Fotografía"
    assert sesiones.elegir_tema([("kids-and-families", "Sesiones familiares")]) == "Sesiones familiares"
    assert sesiones.elegir_tema([]) == ""


def test_sesiones_slug_de_la_propia_pagina(leer_fixture):
    elementos = sesiones.parsear(leer_fixture("calendario_valencia.html"))
    assert len(elementos) == 31
    assert all(e.datos["tienda"] == "valencia" and e.id_externo.startswith("valencia:") for e in elementos)


def test_sesiones_calendario_de_otra_tienda_lanza_error(leer_fixture):
    with pytest.raises(ValueError, match="otra tienda"):
        sesiones.parsear(leer_fixture("calendario_valencia.html"), "parquesur")


def _calendario_en_next_data(datos: dict) -> str:
    """Página al estilo antiguo de Next.js: el calendario dentro de __NEXT_DATA__."""
    contenido = json.dumps({"props": {"pageProps": {"initialData": datos}}}, ensure_ascii=False)
    contenido = contenido.replace("<", "\\u003c")   # como Next.js: nada de «</script>» dentro
    return f'<script id="__NEXT_DATA__" type="application/json">{contenido}</script>'


def test_sesiones_datos_de_respaldo_en_next_data(leer_fixture):
    """Si Apple vuelve a __NEXT_DATA__, el parser encuentra los mismos datos allí."""
    html = leer_fixture("calendario_parquesur.html")
    otra = _calendario_en_next_data(sesiones.datos_calendario(html))
    assert "__next_f" not in otra
    desde_rsc, desde_next = sesiones.parsear(html, "parquesur"), sesiones.parsear(otra, "parquesur")
    assert desde_next == desde_rsc   # Elemento compara todos los campos salvo datos y recogido
    assert [e.datos for e in desde_next] == [e.datos for e in desde_rsc]


def test_sesiones_sesion_ilegible_no_tumba_el_calendario(leer_fixture, caplog):
    datos = sesiones.datos_calendario(leer_fixture("calendario_parquesur.html"))
    rota = datos["schedules"]["7528721422471233536"]
    rota["courseId"] = "no-existe"   # sin curso: sin título
    elementos = sesiones.parsear(_calendario_en_next_data(datos), "parquesur")
    assert len(elementos) == 30 and "parquesur:7528721422471233536" not in ids(elementos)
    assert "sesión ignorada" in caplog.text


def test_sesiones_pagina_sin_datos_lanza_error():
    with pytest.raises(ValueError):
        sesiones.parsear("<html><body>Today at Apple</body></html>", "parquesur")


@pytest.mark.ca("CA1.2")
def test_sesiones_una_tienda_que_falla_no_tumba_las_demas(leer_fixture, caplog):
    cliente = ClienteFalso({
        sesiones.url_calendario("parquesur"): leer_fixture("calendario_parquesur.html"),
        sesiones.url_calendario("valencia"): leer_fixture("calendario_valencia.html"),
        sesiones.url_calendario("xanadu"): requests.Timeout("tarda demasiado"),
    })
    fuente = FuenteSesiones(cliente, slugs=["parquesur", "xanadu", "../admin", "valencia"])
    elementos = fuente.recoger()
    assert len(elementos) == 62
    assert {e.datos["tienda"] for e in elementos} == {"parquesur", "valencia"}
    assert fuente.correctas == ["parquesur", "valencia"]
    assert set(fuente.fallos) == {"xanadu", "../admin"}
    assert not any("admin" in url for url in cliente.pedidas)   # un slug raro ni se pide
    assert "xanadu" in caplog.text


@pytest.mark.ca("CA1.2")
def test_sesiones_si_fallan_todas_lanza_excepcion():
    with pytest.raises(RuntimeError, match="todas"):
        FuenteSesiones(ClienteFalso({}), slugs=["parquesur", "valencia"]).recoger()


def test_sesiones_sin_slugs_usa_la_lista_de_tiendas(leer_fixture):
    cliente = ClienteFalso({
        tiendas.URL_LISTA: leer_fixture("tiendas_storelist.html"),
        sesiones.url_calendario("parquesur"): leer_fixture("calendario_parquesur.html"),
        sesiones.url_calendario("valencia"): leer_fixture("calendario_valencia.html"),
    })
    fuente = FuenteSesiones(cliente)
    elementos = fuente.recoger()
    assert cliente.pedidas[0] == tiendas.URL_LISTA and len(cliente.pedidas) == 13
    assert fuente.correctas == ["parquesur", "valencia"] and len(fuente.fallos) == 10
    assert len(elementos) == 62


def test_sesiones_tienda_sin_sesiones_no_es_un_fallo(leer_fixture):
    datos = sesiones.datos_calendario(leer_fixture("calendario_parquesur.html"))
    datos["schedules"] = {}
    cliente = ClienteFalso({sesiones.url_calendario("parquesur"): _calendario_en_next_data(datos)})
    fuente = FuenteSesiones(cliente, slugs=["parquesur"])
    assert fuente.recoger() == []
    assert fuente.correctas == ["parquesur"] and fuente.fallos == {}


# ============================================== recogida real (solo con --red)
@pytest.fixture(scope="module")
def cliente_real() -> ClienteHTTP:
    """Un único cliente para todos los tests de red: robots.txt y espera de 1 s compartidos."""
    return ClienteHTTP()


@pytest.mark.red
def test_red_seguridad(cliente_real):
    elementos = FuenteSeguridad(cliente_real).recoger()
    comprobar_elementos(elementos, "seguridad")
    print(f"\n[red] seguridad: {len(elementos)} elementos")


@pytest.mark.red
def test_red_versiones(cliente_real):
    elementos = FuenteVersiones(cliente_real).recoger()
    comprobar_elementos(elementos, "versiones")
    print(f"\n[red] versiones: {len(elementos)} elementos")


@pytest.mark.red
def test_red_noticias(cliente_real):
    elementos = FuenteNoticias(cliente_real).recoger()
    comprobar_elementos(elementos, "noticias")
    print(f"\n[red] noticias: {len(elementos)} elementos")


@pytest.mark.red
def test_red_tiendas(cliente_real):
    fuente = FuenteTiendas(cliente_real)
    elementos = fuente.recoger()
    comprobar_elementos(elementos, "tiendas")
    assert fuente.fallos == {}
    assert MADRID <= {e.id_externo for e in elementos if e.datos["provincia"] == "Madrid"}
    for e in elementos:
        assert set(e.datos) == CLAVES_TIENDA and len(e.datos["horario"]) >= 7
    madrid = sum(e.datos["provincia"] == "Madrid" for e in elementos)
    especiales = sum(f["especial"] for e in elementos for f in e.datos["horario"])
    print(f"\n[red] tiendas: {len(elementos)} ({madrid} en Madrid), {especiales} días especiales")


@pytest.mark.red
def test_red_sesiones(cliente_real):
    fuente = FuenteSesiones(cliente_real)   # sin slugs: todas las tiendas de storelist
    elementos = fuente.recoger()
    comprobar_elementos(elementos, "sesiones")
    assert fuente.fallos == {}
    por_tienda = {s: sum(e.datos["tienda"] == s for e in elementos) for s in fuente.correctas}
    print(f"\n[red] sesiones: {len(elementos)} en {len(fuente.correctas)} tiendas {por_tienda}")
