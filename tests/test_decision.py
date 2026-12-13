"""Tests de la capa de decisión: clasificación (R2), recogida (R1), resumen (R3),
estadísticas (R5) y trazas (R6). Sin internet: las fuentes son dobles de prueba."""
from __future__ import annotations

import csv
import importlib.util
import re
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from copiloto import estadisticas, recogida, resumen, trazas
from copiloto.clasificador import REGLAS_FAMILIA, REGLAS_PRIORIDAD, clasificar
from copiloto.config import Config
from copiloto.fuentes.base import Elemento
from copiloto.modelo import FAMILIAS, PRIORIDADES, SIGNIFICADO
from copiloto.recogida import cambios_de_horario, ejecutar_recogida
from copiloto.resumen import longitud_telegram

RAIZ = Path(__file__).resolve().parent.parent
CSV_INGENIERO = RAIZ / "tests" / "datos" / "etiquetado_ingeniero.csv"
AHORA = datetime(2026, 12, 12, 10, 0, tzinfo=ZoneInfo("Europe/Madrid"))   # «hoy» fijo en los tests
HOY = AHORA.date()


# ---------------------------------------------------------------- dobles y datos
class FuenteFalsa:
    """Imita una fuente: devuelve elementos fijos o lanza una excepción."""

    def __init__(self, nombre: str, elementos=(), error: Exception | None = None):
        self.nombre = nombre
        self.elementos = list(elementos)
        self.error = error

    def recoger(self) -> list[Elemento]:
        if self.error:
            raise self.error
        return list(self.elementos)


class SesionesFalsa(FuenteFalsa):
    """Imita FuenteSesiones: recibe las tiendas en `slugs` y anota las leídas en `correctas`."""

    def __init__(self, elementos=()):
        super().__init__("sesiones", elementos)
        self.slugs: list[str] | None = None
        self.correctas: list[str] = []
        self.slugs_recibidos: list[str] = []

    def recoger(self) -> list[Elemento]:
        self.slugs_recibidos = list(self.slugs or [])
        self.correctas = list(self.slugs or [])
        return [e for e in self.elementos if e.datos["tienda"] in self.correctas]


def seg(titulo: str, fecha: str = "2026-12-10", url: str = "") -> Elemento:
    return Elemento("seguridad", url or f"{titulo}|{fecha}", titulo, url, fecha, "Disponible para: …")


def ver(titulo: str, fecha: str = "2026-12-11") -> Elemento:
    url = "https://developer.apple.com/news/releases/" + re.sub(r"\W+", "-", titulo)
    return Elemento("versiones", url, titulo, url, fecha, "View downloads")


def noticia(titulo: str, fecha: str = "2026-12-08", url: str = "https://www.apple.com/newsroom/") -> Elemento:
    return Elemento("noticias", f"{url}#{titulo}", titulo, url, fecha, "Resumen de la noticia")


SEMANA = [{"dia": d, "fecha": None, "horas": "10:00–22:00", "especial": False}
          for d in ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")]


def especial(fecha: str, horas: str) -> dict:
    d = date.fromisoformat(fecha)
    return {"dia": f"{d.day} dic", "fecha": fecha, "horas": horas, "especial": True}


def tienda(horario: list[dict], slug: str = "parquesur", nombre: str = "Apple Parquesur") -> Elemento:
    return Elemento("tiendas", slug, nombre, f"https://www.apple.com/es/retail/{slug}/", datos={
        "slug": slug, "nombre": nombre, "ciudad": "Madrid", "provincia": "Madrid",
        "telefono": "", "direccion": "", "horario": horario})


def sesion(slug: str, n: int, tema: str) -> Elemento:
    inicio = f"2026-12-13T{10 + n:02d}:00:00+01:00"
    return Elemento("sesiones", f"{slug}:{n}", f"Sesión {n}", f"https://www.apple.com/es/today/event/{n}/",
                    inicio, "Descripción breve", datos={
                        "tienda": slug, "inicio": inicio, "fin": "", "titulo": f"Sesión {n}",
                        "descripcion": "Descripción breve", "tema": tema})


def cinco_fuentes() -> list[FuenteFalsa]:
    return [
        FuenteFalsa("seguridad", [seg("iOS 27.2.1 and iPadOS 27.2.1"), seg("Safari 27.2", "2026-12-09")]),
        FuenteFalsa("versiones", [ver("iOS 27.3 RC (24C65)"), ver("Xcode 27.2 (27B52)")]),
        FuenteFalsa("noticias", [noticia("Apple unveils new iMac with M6")]),
        FuenteFalsa("tiendas", [tienda(SEMANA), tienda(SEMANA, "lavaguada", "Apple La Vaguada")]),
        SesionesFalsa([sesion("parquesur", 1, "Foto"), sesion("parquesur", 2, "Música"),
                       sesion("lavaguada", 3, "Foto")]),
    ]


def guardar(almacen, e: Elemento) -> int:
    """Clasifica y guarda un elemento como lo hace la recogida."""
    c = clasificar(e)
    return almacen.guardar_elemento(e, c.familia, c.prioridad, trazas.construir_traza(e, c))


# ------------------------------------------------------------- R2: clasificación
CASOS_REALES = [
    # (fuente, título tal como lo publica Apple, familia, prioridad)
    ("seguridad", "iOS 18.2 and iPadOS 18.2", "iPhone", "seguridad"),
    ("seguridad", "iPadOS 17.7.11", "iPad", "seguridad"),
    ("seguridad", "macOS Sequoia 15.2", "Mac", "seguridad"),
    ("seguridad", "Safari 18.2", "Mac", "seguridad"),
    ("seguridad", "Security Update 2026-001 Catalina", "Mac", "seguridad"),
    ("seguridad", "watchOS 11.2", "Watch", "seguridad"),
    ("seguridad", "tvOS 18.2", "TV", "seguridad"),
    ("seguridad", "visionOS 2.2", "Vision", "seguridad"),
    ("seguridad", "AirPods Firmware Update 7B19", "AirPods", "seguridad"),
    ("seguridad", "HomeView Software Version 27.3", "Home", "seguridad"),
    ("seguridad", "Xcode 16.2", "Otros", "seguridad"),
    ("versiones", "iOS 18.2 beta 3 (22C5131e)", "iPhone", "beta"),
    ("versiones", "macOS 15.2 RC (24C98)", "Mac", "beta"),
    ("versiones", "iOS 18.2 Release Candidate", "iPhone", "beta"),
    ("versiones", "AirPods beta (9A292e)", "AirPods", "beta"),
    ("versiones", "iPadOS 27.3 beta 2 v2 (24C5049f)", "iPad", "beta"),
    ("versiones", "Xcode 16.2 (16C5032a)", "Otros", "final"),
    ("versiones", "tvOS 27.2.1 (24K157)", "TV", "final"),
    ("versiones", "HomeView Software 27.3 (24V669)", "Home", "final"),
    ("versiones", "TestFlight Update", "Otros", "noticia"),  # decisión del ingeniero (13 dic): regla P3
    ("noticias", "Apple unveils new iMac with M6", "Mac", "noticia"),
    ("noticias", "Apple introduces the new 14-inch MacBook Pro with M6", "Mac", "noticia"),
    ("noticias", "Apple TV becomes the new U.S. home of F1 ACADEMY™, the all-female racing series", "TV", "noticia"),
    ("noticias", "Apple reports fourth quarter results", "Otros", "noticia"),
    ("tiendas", "Apple Parquesur · nuevo horario: 24 dic 10:00–18:00", "Otros", "tienda"),
]


@pytest.mark.ca("CA2.1")
@pytest.mark.parametrize("fuente,titulo,familia,prioridad", CASOS_REALES)
def test_clasifica_familia_y_prioridad(fuente, titulo, familia, prioridad):
    c = clasificar(Elemento(fuente, "x", titulo))
    assert (c.familia, c.prioridad) == (familia, prioridad)
    assert c.familia in FAMILIAS and c.prioridad in PRIORIDADES
    assert [r[:1] for r in c.reglas] == ["P", "F"], "una regla de prioridad y una de familia, con su id"


@pytest.mark.ca("CA2.1")
def test_si_nombra_varias_plataformas_gana_la_primera():
    c = clasificar(seg("Background Security Improvements for iOS, iPadOS, and macOS"))
    assert c.familia == "iPhone"
    assert c.reglas[1] == "F1: el título nombra «iOS» antes que «iPadOS», «macOS» → familia iPhone"
    assert clasificar(seg("watchOS 27 and iOS 27")).familia == "Watch"


@pytest.mark.ca("CA2.1")
def test_palabras_completas_y_con_las_mayusculas_de_apple():
    familia = lambda titulo: clasificar(noticia(titulo)).familia  # noqa: E731
    assert familia("How to watch the Apple keynote") == "Otros"     # «watch» (verbo) no es Apple Watch
    assert familia("Apple brings new features to your home") == "Otros"
    assert familia("iPadOS 26.7.4 (23H226)") == "iPad"             # «iOS» no está dentro de «iPadOS»
    assert familia("Apple Watch Series 12 arrives") == "Watch"


@pytest.mark.ca("CA2.1")
def test_reglas_como_datos_con_regla_por_defecto():
    assert [r.id for r in REGLAS_PRIORIDAD] == ["P1", "P2", "P3", "P4", "P5", "P6", "P7"]
    assert all(r.condicion_texto and r.prioridad in PRIORIDADES for r in REGLAS_PRIORIDAD)
    assert REGLAS_PRIORIDAD[-1].condicion(Elemento("hello", "x", "Comunicado")), "P7 se cumple siempre"
    assert {r.familia for r in REGLAS_FAMILIA} | {"Otros"} == set(FAMILIAS)
    c = clasificar(Elemento("fuente-nueva", "x", "Algo sin plataforma"))
    assert (c.familia, c.prioridad) == ("Otros", "noticia")
    assert c.reglas[0].startswith("P7") and c.reglas[1].startswith("F9")


@pytest.mark.ca("CA2.2")
def test_etiquetado_del_ingeniero():
    with open(CSV_INGENIERO, encoding="utf-8", newline="") as f:
        filas = list(csv.DictReader(f))
    assert len(filas) == 20
    assert list(filas[0]) == ["fuente", "titulo", "familia", "prioridad"]
    assert {f["fuente"] for f in filas} <= {"seguridad", "versiones", "noticias"}
    if any(not f["familia"].strip() or not f["prioridad"].strip() for f in filas):
        pytest.skip("pendiente: el ingeniero debe etiquetar")
    fallos = []
    for f in filas:
        c = clasificar(Elemento(f["fuente"], "x", f["titulo"]))
        esperado = (f["familia"].strip(), f["prioridad"].strip())
        if (c.familia, c.prioridad) != esperado:
            fallos.append(f"  {f['titulo']}: robot {c.familia}/{c.prioridad}, ingeniero {esperado[0]}/{esperado[1]}")
    aciertos = len(filas) - len(fallos)
    assert aciertos >= 18, f"{aciertos}/20 aciertos. Fallos:\n" + "\n".join(fallos)


def test_script_etiquetar_guarda_y_reanuda(tmp_path):
    spec = importlib.util.spec_from_file_location("etiquetar", RAIZ / "scripts" / "etiquetar.py")
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    ruta = tmp_path / "etiquetas.csv"
    modulo.guardar([
        {"fuente": "seguridad", "titulo": "Safari 27.2", "familia": "", "prioridad": ""},
        {"fuente": "noticias", "titulo": "Apple reports fourth quarter results", "familia": "", "prioridad": ""},
    ], ruta)
    silencio = lambda *_: None  # noqa: E731

    respuestas = iter(["3", "x", "1", "q"])      # Mac; número no válido; 🔴 seguridad; salir
    assert modulo.etiquetar(modulo.leer(ruta), ruta, entrada=lambda _: next(respuestas), salida=silencio) == 1
    filas = modulo.leer(ruta)
    assert (filas[0]["familia"], filas[0]["prioridad"]) == ("Mac", "seguridad")
    assert (filas[1]["familia"], filas[1]["prioridad"]) == ("", "")

    respuestas = iter(["9", "5"])                # reanuda: solo pregunta la fila pendiente
    assert modulo.etiquetar(modulo.leer(ruta), ruta, entrada=lambda _: next(respuestas), salida=silencio) == 2
    assert (modulo.leer(ruta)[1]["familia"], modulo.leer(ruta)[1]["prioridad"]) == ("Otros", "noticia")


# ------------------------------------------------------------------ R1: recogida
@pytest.mark.ca("CA1.1")
def test_recogida_guarda_lo_nuevo_sin_duplicados(almacen):
    fuentes = cinco_fuentes()
    primera = ejecutar_recogida(almacen, fuentes, ahora=AHORA)
    assert primera.errores == {}
    assert primera.por_fuente == {"seguridad": 2, "versiones": 2, "noticias": 1, "tiendas": 2, "sesiones": 3}
    assert len(primera.nuevos) == 5
    assert almacen.contar_elementos() == {"seguridad": 2, "versiones": 2, "noticias": 1}
    assert [t["slug"] for t in almacen.tiendas()] == ["lavaguada", "parquesur"]
    assert len(almacen.todas_las_sesiones()) == 3

    segunda = ejecutar_recogida(almacen, fuentes, ahora=AHORA)
    assert segunda.nuevos == [] and segunda.alertas == []
    assert almacen.contar_elementos() == {"seguridad": 2, "versiones": 2, "noticias": 1}
    assert len(almacen.todas_las_sesiones()) == 3


@pytest.mark.ca("CA1.2")
def test_una_fuente_que_falla_no_para_la_recogida(almacen):
    fuentes = [FuenteFalsa("seguridad", error=ConnectionError("sin red")),
               FuenteFalsa("noticias", [noticia("Apple reports fourth quarter results")])]
    informe = ejecutar_recogida(almacen, fuentes, ahora=AHORA)
    assert informe.errores == {"seguridad": "ConnectionError: sin red"}
    assert almacen.errores_recientes()[0]["fuente"] == "seguridad"
    assert almacen.contar_elementos() == {"noticias": 1}
    assert almacen.ultima_ejecucion()["resumen"]["errores"] == informe.errores


def test_linea_base_en_la_primera_recogida(almacen):
    fuente = FuenteFalsa("seguridad", [
        seg("iOS 27.2.1 and iPadOS 27.2.1", "2026-12-10"),     # reciente: novedad
        seg("iOS 26.0", "2025-09-15"),                         # antiguo: histórico
        Elemento("seguridad", "sin-fecha", "visionOS 27"),     # sin fecha: histórico
    ])
    informe = ejecutar_recogida(almacen, [fuente], ahora=AHORA)
    assert informe.historicos == 2
    assert [almacen.elemento(i)["titulo"] for i in informe.alertas] == ["iOS 27.2.1 and iPadOS 27.2.1"]
    assert [f["titulo"] for f in almacen.pendientes()] == ["iOS 27.2.1 and iPadOS 27.2.1"]
    # Después de la primera recogida ya no hay línea base: lo nuevo avisa aunque su fecha sea antigua.
    fuente.elementos.append(seg("watchOS 11.6.2", "2026-02-05"))
    informe = ejecutar_recogida(almacen, [fuente], ahora=AHORA)
    assert informe.historicos == 0 and len(informe.alertas) == 1


def test_sesiones_usan_las_tiendas_guardadas(almacen):
    sesiones = SesionesFalsa([sesion("parquesur", 1, "Foto"), sesion("parquesur", 2, "Música"),
                              sesion("lavaguada", 3, "Arte"), sesion("xanadu", 4, "Foto")])
    tiendas = FuenteFalsa("tiendas", [tienda(SEMANA), tienda(SEMANA, "lavaguada", "Apple La Vaguada")])
    ejecutar_recogida(almacen, [sesiones, tiendas], ahora=AHORA)    # sesiones va primero en la lista
    assert sesiones.slugs_recibidos == ["lavaguada", "parquesur"]   # pero se ejecuta después de tiendas
    assert len(almacen.sesiones("parquesur")) == 2 and len(almacen.sesiones("lavaguada")) == 1
    assert almacen.sesiones("xanadu") == []
    assert almacen.contar_elementos() == {}                         # las sesiones no van a `elementos`

    sesiones.elementos = [sesion("parquesur", 5, "Arte")]
    ejecutar_recogida(almacen, [tiendas, sesiones], ahora=AHORA)
    assert [s["id_externo"] for s in almacen.sesiones("parquesur")] == ["parquesur:5"]
    assert almacen.sesiones("lavaguada") == []                      # leída bien y sin sesiones: se vacía


def test_fuentes_por_defecto_comparten_un_cliente():
    pytest.importorskip("copiloto.fuentes.sesiones")
    from tests.falsos import ClienteFalso

    cliente = ClienteFalso({})
    fuentes = recogida.fuentes_por_defecto(cliente)
    assert [f.nombre for f in fuentes] == ["seguridad", "versiones", "noticias", "tiendas", "sesiones"]
    assert all(getattr(f, "cliente", cliente) is cliente for f in fuentes)


# --------------------------------------------------------- R1b: tiendas
@pytest.mark.ca("CA1b.1")
def test_alerta_cuando_cambia_el_horario_de_una_tienda(almacen):
    fuente = FuenteFalsa("tiendas", [tienda(SEMANA + [especial("2026-12-24", "10:00–21:00")])])
    assert ejecutar_recogida(almacen, [fuente], ahora=AHORA).alertas == []    # tienda nueva
    assert ejecutar_recogida(almacen, [fuente], ahora=AHORA).alertas == []    # sin cambios

    fuente.elementos = [tienda(SEMANA + [especial("2026-12-24", "10:00–18:00")])]
    informe = ejecutar_recogida(almacen, [fuente], ahora=AHORA)
    assert len(informe.alertas) == 1
    fila = almacen.elemento(informe.alertas[0])
    assert (fila["fuente"], fila["prioridad"]) == ("tiendas", "tienda")
    assert fila["titulo"] == "Apple Parquesur · nuevo horario: 24 dic 10:00–18:00"
    assert "antes: 10:00–21:00" in fila["detalle"]
    assert almacen.contar_elementos() == {"tiendas": 1}     # solo la alerta; las tiendas van a su tabla
    assert almacen.tienda("parquesur")["horario"][-1]["horas"] == "10:00–18:00"
    assert "24 dic: 10:00–18:00 (antes: 10:00–21:00)" in trazas.explicar(fila)
    assert ejecutar_recogida(almacen, [fuente], ahora=AHORA).alertas == []    # el mismo cambio no se repite


@pytest.mark.ca("CA1b.1")
def test_cambios_de_horario_se_comparan_dia_a_dia():
    antes = SEMANA + [especial("2026-12-10", "Cerrado"), especial("2026-12-24", "10:00–21:00")]
    nuevo = ([dict(h, horas="10:00–21:00") if h["dia"] == "lunes" else h for h in SEMANA]
             + [especial("2026-12-24", "10:00 - 21:00"),       # mismo horario con otro guion: no cambia
                especial("2026-12-31", "10:00–17:00")])        # festivo nuevo
    cambios = cambios_de_horario(antes, nuevo, HOY)
    assert [(c["etiqueta"], c["horas"], c["antes"]) for c in cambios] == [
        ("lunes", "10:00–21:00", "10:00–22:00"),
        ("31 dic", "10:00–17:00", None),
    ]
    sin_aviso = SEMANA + [
        especial("2026-12-10", "10:00–22:00"),                                     # día ya pasado
        {"dia": "Lunes", "fecha": "2026-12-14", "horas": "10:00–22:00", "especial": False},  # día normal nuevo
    ]                                                                              # y el 24 dic desaparece
    assert cambios_de_horario(antes, sin_aviso, HOY) == []
    assert cambios_de_horario(None, nuevo, HOY) == [] and cambios_de_horario([], nuevo, HOY) == []


# ------------------------------------------------------------- R3: resumen
@pytest.mark.ca("CA3.1")
def test_resumen_unico_ordenado_por_prioridad(almacen):
    for e in [noticia("Apple reports fourth quarter results"), ver("Xcode 27.2 (27B52)"),
              ver("iOS 27.3 RC (24C65)"),
              seg("iOS 27.2.1 and iPadOS 27.2.1", url="https://support.apple.com/es-es/125884"),
              Elemento("tiendas", "horario:parquesur:1", "Apple Parquesur · nuevo horario: 24 dic 10:00–18:00")]:
        guardar(almacen, e)
    texto = resumen.resumen_diario(almacen, Config())
    cabeceras = ["<b>🔴 Seguridad</b>", "<b>🏬 Tiendas</b>", "<b>🟠 Versión final</b>",
                 "<b>🟡 Beta / RC</b>", "<b>⚪ Noticia</b>"]
    posiciones = [texto.index(c) for c in cabeceras]
    assert posiciones == sorted(posiciones)
    assert texto.count("📋 <b>Resumen diario</b>") == 1 and "5 novedades" in texto
    assert '<a href="https://support.apple.com/es-es/125884">iOS 27.2.1 and iPadOS 27.2.1</a> · iPhone' in texto
    assert "/porque" not in texto                                  # comando retirado (v1.2)
    assert all(significado in texto for significado in SIGNIFICADO.values())   # cada color con su texto
    assert longitud_telegram(texto) <= 4096
    assert almacen.pendientes() == []                              # marcar=True: ya están enviados
    assert resumen.resumen_diario(almacen, Config()) == resumen.SIN_CAMBIOS


@pytest.mark.ca("CA3.1")
def test_resumen_largo_cabe_en_un_mensaje(almacen):
    for i in range(300):
        guardar(almacen, noticia(f"Noticia {i:03d} con un título bastante largo 🍏 " + "x" * 60,
                                 url=f"https://www.apple.com/newsroom/2026/12/{i}/"))
    texto = resumen.resumen_diario(almacen, Config())
    assert longitud_telegram(texto) <= 4096
    m = re.search(r"… y (\d+) más", texto)
    assert m, "si no cabe, recorta y dice cuántos faltan"
    assert len(almacen.pendientes()) == int(m.group(1))           # lo que no cabe sigue pendiente


@pytest.mark.ca("CA3.1")
def test_resumen_escapa_el_html_de_las_fuentes(almacen):
    guardar(almacen, noticia("Apple <b>rompe</b> & co", url="https://x.test/?a=1&b=2"))
    texto = resumen.resumen_diario(almacen, Config(), marcar=False)
    assert "Apple &lt;b&gt;rompe&lt;/b&gt; &amp; co" in texto
    assert 'href="https://x.test/?a=1&amp;b=2"' in texto
    assert len(almacen.pendientes()) == 1                           # marcar=False no marca nada


@pytest.mark.ca("CA3.2")
def test_sin_novedades_sin_cambios_o_nada(almacen):
    assert resumen.resumen_diario(almacen, Config()) == "✅ Sin cambios desde el último resumen."
    assert resumen.resumen_diario(almacen, Config(resumen_sin_cambios=False)) is None


def test_resumen_bajo_demanda_no_marca_ni_muestra_la_linea_base(almacen):
    fuente = FuenteFalsa("seguridad", [seg("iOS 27.2.1 and iPadOS 27.2.1"), seg("iOS 26.0", "2025-09-15")])
    ejecutar_recogida(almacen, [fuente], ahora=AHORA)
    texto = resumen.resumen_bajo_demanda(almacen)
    assert "iOS 27.2.1" in texto and "iOS 26.0" not in texto
    assert len(almacen.pendientes()) == 1
    almacen.marcar_notificados([f["id"] for f in almacen.pendientes()])
    assert "iOS 27.2.1" in resumen.resumen_bajo_demanda(almacen)   # las últimas 24 h, enviadas o no


# --------------------------------------------------------- R5: estadísticas
@pytest.mark.ca("CA5.1")
def test_grafica_de_seguridad_por_plataforma_y_mes(almacen):
    assert estadisticas.grafica_seguridad(almacen, hoy=HOY) is None          # sin datos, sin gráfica
    for i, titulo in enumerate(["iOS 27.2 and iPadOS 27.2", "macOS Tahoe 26.7.2", "watchOS 27.2", "Xcode 27.2"]):
        guardar(almacen, seg(titulo, (HOY - timedelta(days=40 * i)).isoformat()))
    guardar(almacen, seg("iOS 17.0", (HOY - timedelta(days=500)).isoformat()))   # fuera de los 12 meses
    tabla = estadisticas.tabla_seguridad(almacen, hoy=HOY)
    assert tabla.shape == (4, 12)
    assert list(tabla.index) == ["iPhone", "Mac", "Watch", "Otros"]
    assert int(tabla.to_numpy().sum()) == 4
    png = estadisticas.grafica_seguridad(almacen, hoy=HOY)
    assert png.startswith(b"\x89PNG")


@pytest.mark.ca("CA5.2")
def test_tiempo_medio_entre_versiones_de_ios(almacen):
    assert estadisticas.tiempo_medio_ios(almacen) is None
    for titulo, fecha in [
        ("iOS 26.1 and iPadOS 26.1", "2026-01-01"),
        ("iOS 18.7.2 and iPadOS 18.7.2", "2026-01-01"),   # el mismo día cuenta una vez
        ("iOS 26.2", "2026-01-11"),
        ("iOS 26.3 and iPadOS 26.3", "2026-01-31"),
        ("iPadOS 17.7.10", "2026-01-05"),                  # no es iOS
        ("macOS Tahoe 26.2", "2026-01-20"),                # no es iOS
        ("Background Security Improvements for iOS, iPadOS, and macOS", "2026-01-25"),  # no empieza por iOS
    ]:
        guardar(almacen, seg(titulo, fecha))
    assert estadisticas.tiempo_medio_ios(almacen) == pytest.approx(15.0)     # (10 + 20) / 2
    assert "15,0 días (calculado con 3 fechas" in estadisticas.texto_stats(almacen)


@pytest.mark.ca("CA1b.5")
def test_stats_de_sesiones_por_tienda_y_por_tema(almacen):
    ejecutar_recogida(almacen, cinco_fuentes(), ahora=AHORA)
    texto = estadisticas.texto_stats(almacen)
    assert "<b>Sesiones de Today at Apple</b> (total: 3)" in texto
    assert "• Apple Parquesur: 2" in texto and "• Apple La Vaguada: 1" in texto
    assert "• Foto: 2" in texto and "• Música: 1" in texto


@pytest.mark.ca("CA1c.5", "CA1d.4")
def test_stats_muestra_contadores_sin_datos_personales(almacen):
    almacen.guardar_tienda("parquesur", "Apple Parquesur", SEMANA)
    for slug in ("parquesur", "parquesur", "xanadu"):
        almacen.incrementar("cita", slug)
    for tipo in ("ssr", "llamada", "llamada"):
        almacen.incrementar("ac", tipo)
    texto = estadisticas.texto_stats(almacen)
    assert "<b>Guías de cita por tienda</b> (total: 3)" in texto
    assert "• Apple Parquesur: 2" in texto and "• xanadu: 1" in texto
    assert "• 📞 Llamada al soporte: 2" in texto and "• 🟢 Posible Sustitución Rápida: 1" in texto
    # Solo contadores: la tabla guarda tipo, clave y número. No hay ningún campo para datos del cliente.
    columnas = [c[1] for c in almacen._con.execute("PRAGMA table_info(contadores)")]
    assert columnas == ["tipo", "clave", "n"]
    assert longitud_telegram(texto) <= 4096


# ------------------------------------------------------- R6: auditabilidad
@pytest.mark.ca("CA6.1")
def test_cada_elemento_guarda_su_traza(almacen):
    fuentes = cinco_fuentes()
    informe = ejecutar_recogida(almacen, fuentes, ahora=AHORA)
    fuentes[3].elementos = [tienda(SEMANA[:-1] + [dict(SEMANA[-1], horas="Cerrado")])]   # el domingo cierra
    informe_tienda = ejecutar_recogida(almacen, fuentes, ahora=AHORA)
    assert len(informe_tienda.alertas) == 1
    for id_ in informe.nuevos + informe_tienda.alertas:
        fila = almacen.elemento(id_)
        traza = fila["traza"]
        assert {"fuente", "url", "recogido", "reglas", "familia", "prioridad"} <= set(traza)
        assert (traza["fuente"], traza["familia"], traza["prioridad"]) == \
               (fila["fuente"], fila["familia"], fila["prioridad"])
        assert traza["recogido"] and traza["reglas"]
    traza_tienda = almacen.elemento(informe_tienda.alertas[0])["traza"]
    assert traza_tienda["reglas"][0].startswith("P2") and traza_tienda["alerta"] is True


@pytest.mark.ca("CA6.1")
def test_la_traza_se_explica_en_lenguaje_claro(almacen):
    """La traza guardada (CA6.1) se puede explicar en lenguaje claro y sin HTML ajeno."""
    e = seg("iOS 27.2.1 and iPadOS 27.2.1 <script>", "2026-11-09", url="https://support.apple.com/es-es/125884")
    informe = ejecutar_recogida(almacen, [FuenteFalsa("seguridad", [e])], ahora=AHORA)
    texto = trazas.explicar(almacen.elemento(informe.nuevos[0]))
    assert "🔎 <b>¿Por qué?</b>" in texto
    assert "Actualizaciones de seguridad de Apple" in texto
    assert "Publicado:</b> 9 nov 2026" in texto and "Recogido:</b>" in texto
    assert "P1: la fuente es la página de seguridad de Apple → 🔴 Seguridad" in texto
    assert "F1: el título nombra «iOS» antes que «iPadOS» → familia iPhone" in texto
    assert "&lt;script&gt;" in texto and "<script>" not in texto
    assert "histórico" in texto            # 9 nov es anterior a la línea base de la primera recogida


@pytest.mark.ca("CA2.1")
@pytest.mark.parametrize("titulo", [
    "TestFlight 4.2 (2041)",
    "App Store Connect 2.1 for iOS",
    "Transporter 1.3.4 (23)",
])
def test_herramientas_de_desarrollo_bajan_a_informativo(titulo):
    """Decisión del ingeniero (13 dic 2026): las herramientas para desarrolladores no meten ruido."""
    from copiloto.clasificador import clasificar
    c = clasificar(Elemento("versiones", titulo, titulo))
    assert c.prioridad == "noticia"
    assert c.reglas[0].startswith("P3")
    # Una beta de una herramienta también baja a ⚪: la regla P3 va antes que la de betas.
    assert clasificar(Elemento("versiones", "b", titulo + " beta")).prioridad == "noticia"


def test_xcode_sigue_en_otros_y_con_prioridad_de_version():
    """Decisión del ingeniero (13 dic 2026): Xcode → familia Otros; no es una herramienta 'ruidosa'."""
    from copiloto.clasificador import clasificar
    c = clasificar(Elemento("versiones", "x", "Xcode 27.3 (27C101)"))
    assert (c.familia, c.prioridad) == ("Otros", "final")
