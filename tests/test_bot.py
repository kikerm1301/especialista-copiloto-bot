"""Tests de la capa de acción: bot de Telegram, respuestas, línea de órdenes y entrega (.zip).

Ninguno usa internet:
- `BotFalso` ocupa el lugar del bot de Telegram y anota lo que el robot enviaría.
- `despachar()` reparte un update entre los handlers como `Application.process_update`
  (por grupos; en cada grupo, el primer handler que lo acepta), sin conectar con Telegram.
- La recogida programada se sustituye por una función falsa: no descarga nada.
"""
from __future__ import annotations

import asyncio
import importlib.util
import logging
import shutil
import subprocess
import time
import zipfile
from dataclasses import replace
from datetime import date, datetime, timedelta
from datetime import time as Hora
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from telegram import Update
from telegram.ext import ApplicationHandlerStop, CallbackContext

from copiloto import __main__ as principal
from copiloto import bot, respuestas
from copiloto.config import Config
from copiloto.fuentes.base import Elemento

RAIZ = Path(__file__).resolve().parent.parent
ZONA = ZoneInfo("Europe/Madrid")
AUTORIZADO = 1111
INTRUSO = 6666
TOKEN_PRUEBA = "123456:token-de-prueba"       # nunca el token real

TIENDAS = (   # slug, nombre, ciudad, provincia
    ("puertadelsol", "Puerta del Sol", "Madrid", "Madrid"),
    ("parquesur", "Parquesur", "Leganés", "Madrid"),
    ("lavaguada", "La Vaguada", "Madrid", "Madrid"),
    ("xanadu", "Xanadú", "Arroyomolinos", "Madrid"),
    ("granplaza2", "Gran Plaza 2", "Majadahonda", "Madrid"),
    ("passeigdegracia", "Passeig de Gràcia", "Barcelona", "Barcelona"),
    ("colon", "Colón", "Valencia", "Valencia"),
)
HORARIO = [
    {"dia": d, "fecha": None, "horas": "10:00–22:00", "especial": False}
    for d in ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")
] + [{"dia": "24 dic", "fecha": "2026-12-24", "horas": "10:00–18:00", "especial": True}]


# ================================================================== dobles de Telegram
class BotFalso:
    """Ocupa el lugar del bot de Telegram: anota cada llamada a la API en lugar de hacerla."""

    username = "copiloto_test_bot"
    defaults = None

    def __init__(self) -> None:
        self.llamadas: list[tuple[str, dict[str, Any]]] = []

    def _anotar(self, metodo: str, kwargs: dict[str, Any]) -> bool:
        self.llamadas.append((metodo, kwargs))
        return True

    async def send_message(self, *args: Any, **kwargs: Any) -> bool:
        return self._anotar("send_message", kwargs)

    async def send_photo(self, *args: Any, **kwargs: Any) -> bool:
        return self._anotar("send_photo", kwargs)

    async def edit_message_text(self, *args: Any, **kwargs: Any) -> bool:
        return self._anotar("edit_message_text", kwargs)

    async def answer_callback_query(self, *args: Any, **kwargs: Any) -> bool:
        return self._anotar("answer_callback_query", kwargs)

    async def send_chat_action(self, *args: Any, **kwargs: Any) -> bool:
        return self._anotar("send_chat_action", kwargs)

    def visibles(self) -> list[tuple[str, dict[str, Any]]]:
        """Lo que ve el usuario: mensajes, fotos y mensajes editados, en orden."""
        return [(m, k) for m, k in self.llamadas if m in ("send_message", "send_photo", "edit_message_text")]

    def textos(self) -> list[str]:
        return [k.get("text") or k.get("caption") or "" for _, k in self.visibles()]


def _chat(chat_id: int) -> dict[str, Any]:
    return {"id": chat_id, "type": "private", "first_name": "Ana"}


def _usuario(chat_id: int) -> dict[str, Any]:
    return {"id": chat_id, "is_bot": False, "first_name": "Ana"}


def update_mensaje(falso: BotFalso, chat_id: int, texto: str) -> Update:
    """Update de Telegram con un mensaje de texto (un comando si empieza por /)."""
    mensaje = {"message_id": 10, "date": int(time.time()), "chat": _chat(chat_id),
               "from": _usuario(chat_id), "text": texto}
    if texto.startswith("/"):
        mensaje["entities"] = [{"type": "bot_command", "offset": 0, "length": len(texto.split()[0])}]
    return Update.de_json({"update_id": 1, "message": mensaje}, falso)


def update_boton(falso: BotFalso, chat_id: int, datos: str, con_foto: bool = False) -> Update:
    """Update de Telegram: el usuario pulsa un botón con `callback_data = datos`."""
    mensaje: dict[str, Any] = {"message_id": 20, "date": int(time.time()), "chat": _chat(chat_id),
                               "from": {"id": 99, "is_bot": True, "first_name": "Copiloto"}}
    if con_foto:
        mensaje["photo"] = [{"file_id": "f", "file_unique_id": "u", "width": 90, "height": 90}]
    else:
        mensaje["text"] = "Mensaje anterior del bot"
    consulta = {"id": "c1", "from": _usuario(chat_id), "chat_instance": "ci", "message": mensaje, "data": datos}
    return Update.de_json({"update_id": 2, "callback_query": consulta}, falso)


async def _despachar(app: Any, update: Update) -> None:
    for grupo in sorted(app.handlers):
        try:
            for handler in app.handlers[grupo]:
                comprobacion = handler.check_update(update)
                if comprobacion is not None and comprobacion is not False:
                    contexto = CallbackContext.from_update(update, app)
                    await handler.handle_update(update, app, comprobacion, contexto)
                    break
        except ApplicationHandlerStop:
            return


def despachar(app: Any, update: Update) -> None:
    """Reparte un update entre los handlers igual que `Application.process_update`, sin red."""
    asyncio.run(_despachar(app, update))


def aceptan(app: Any, update: Update, grupo: int = 0) -> list[Any]:
    """Handlers de un grupo que aceptarían el update."""
    return [h for h in app.handlers.get(grupo, []) if h.check_update(update) not in (None, False)]


def datos_botones(kwargs: dict[str, Any]) -> list[str]:
    """callback_data de los botones de un mensaje enviado."""
    teclado = kwargs.get("reply_markup")
    return [b.callback_data for fila in teclado.inline_keyboard for b in fila] if teclado else []


def contexto_de_tarea(app: Any, falso: BotFalso, **cambios: Any) -> SimpleNamespace:
    """Contexto de una tarea de la JobQueue: el bot falso y los datos de la aplicación."""
    return SimpleNamespace(bot=falso, bot_data={**app.bot_data, **cambios})


# ============================================================================ datos
def poblar(almacen: Any, hoy: date, n_elementos: int = 300) -> None:
    """BD de prueba: 7 tiendas, 44 sesiones en Parquesur y `n_elementos` elementos clasificados."""
    from copiloto import clasificador, trazas

    for slug, nombre, ciudad, provincia in TIENDAS:
        almacen.guardar_tienda(slug, nombre, HORARIO, ciudad=ciudad, provincia=provincia,
                               telefono="+34 910 000 000", direccion=f"Calle {nombre} 1",
                               url=f"https://www.apple.com/es/retail/{slug}/")
    sesiones = []

    def sesion(dias: int, hora: int, titulo: str) -> None:
        inicio = datetime.combine(hoy + timedelta(days=dias), Hora(hora), ZONA)
        sesiones.append({
            "id_externo": f"parquesur:{dias}-{hora}", "inicio": inicio.isoformat(),
            "fin": (inicio + timedelta(minutes=30)).isoformat(), "titulo": titulo,
            "descripcion": f"Descripción de {titulo}. " * 4, "tema": "Foto", "url": "",
        })

    for d in range(14):
        sesion(d, 11, "Retratos con iPhone" if d == 1 else f"Foto {d}")
        sesion(d, 17, f"Música {d}")
        sesion(d, 19, f"Arte {d}")
    sesion(-1, 12, "Sesión de ayer")
    sesion(20, 12, "Sesión lejana")
    almacen.reemplazar_sesiones("parquesur", sesiones)

    titulos = {
        "seguridad": "About the security content of iOS 26.{i}",
        "versiones": "macOS 26.{i} beta {i}",
        "noticias": "Apple presenta el iPad <b>{i}</b> & más",
    }
    for i in range(n_elementos):
        fuente = ("seguridad", "versiones", "noticias")[i % 3]
        e = Elemento(fuente=fuente, id_externo=f"{fuente}-{i}", titulo=titulos[fuente].format(i=i),
                     url=f"https://www.apple.com/{fuente}/{i}", fecha=(hoy - timedelta(days=i)).isoformat())
        c = clasificador.clasificar(e)
        almacen.guardar_elemento(e, c.familia, c.prioridad, trazas.construir_traza(e, c))


@pytest.fixture
def config() -> Config:
    return Config(telegram_token=TOKEN_PRUEBA, chats_autorizados=frozenset({AUTORIZADO}),
                  intervalo_recogida_min=45, hora_resumen="08:30")


@pytest.fixture
def ahora() -> datetime:
    return datetime.now(ZONA)


@pytest.fixture
def lleno(almacen: Any, ahora: datetime) -> Any:
    """Almacén en memoria con cientos de elementos, 7 tiendas y sesiones (CA4.1)."""
    poblar(almacen, ahora.date())
    return almacen


@pytest.fixture
def app(config: Config, lleno: Any) -> Any:
    return bot.construir_aplicacion(config, lleno)


# =================================================================== CA7.2 seguridad
EJEMPLOS_MENSAJE = ("/start", "/ayuda", "/resumen", "/seguridad", "/dispositivo iphone", "/tienda",
                    "/tienda parquesur mañana", "/cita sol", "/ac", "/cmp",
                    "/inventado", "hola robot")
EJEMPLOS_BOTON = ("ac", "ac|c=si", "acpq|3", "cita", "cita|parquesur", "ses|parquesur", "cmp",
                  "tiendas|madrid", "fam|iPhone", "boton-de-otra-version")


def _lleva_filtro(filtro: Any, chats: frozenset[int]) -> bool:
    """True si el filtro de chats autorizados es una condición obligatoria (unida con &)."""
    if isinstance(filtro, bot.FiltroChatsAutorizados):
        return filtro.chats == chats
    if getattr(filtro, "and_filter", None) is not None:
        return _lleva_filtro(filtro.base_filter, chats) or _lleva_filtro(filtro.and_filter, chats)
    return False


@pytest.mark.ca("CA7.2")
def test_todos_los_handlers_llevan_el_filtro_de_chats_autorizados(app, config):
    handlers = app.handlers[0]
    assert len(handlers) >= 15
    for handler in handlers:
        assert _lleva_filtro(getattr(handler, "filters", None), config.chats_autorizados), handler
    assert [type(h) for h in app.handlers[-1]] == [bot.Guardian]


@pytest.mark.ca("CA7.2")
def test_un_chat_no_autorizado_no_pasa_el_filtro_y_uno_autorizado_si(app):
    falso = BotFalso()
    for ejemplo in EJEMPLOS_MENSAJE + EJEMPLOS_BOTON:
        crear = update_mensaje if ejemplo in EJEMPLOS_MENSAJE else update_boton
        assert aceptan(app, crear(falso, AUTORIZADO, ejemplo)), f"nadie atiende {ejemplo!r}"
        assert not aceptan(app, crear(falso, INTRUSO, ejemplo)), f"{ejemplo!r} de un intruso pasa el filtro"
        assert aceptan(app, crear(falso, INTRUSO, ejemplo), grupo=-1), "el guardián no lo corta"


@pytest.mark.ca("CA7.2")
def test_un_chat_no_autorizado_no_recibe_respuesta_y_queda_en_el_log(app, caplog):
    falso = BotFalso()
    with caplog.at_level(logging.WARNING, logger="copiloto.bot"):
        despachar(app, update_mensaje(falso, INTRUSO, "/ayuda"))
        despachar(app, update_mensaje(falso, INTRUSO, "hola"))
        despachar(app, update_boton(falso, INTRUSO, "ac|c=si"))
    assert falso.llamadas == []
    assert str(INTRUSO) in caplog.text and "no está autorizado" in caplog.text
    despachar(app, update_mensaje(falso, AUTORIZADO, "/ayuda"))
    assert "EspecialistaCopiloto" in falso.textos()[0]


@pytest.mark.ca("CA7.2")
def test_sin_chats_autorizados_no_responde_a_nadie_y_avisa_al_arrancar(almacen, caplog):
    vacia = Config(telegram_token=TOKEN_PRUEBA)
    with caplog.at_level(logging.WARNING, logger="copiloto.bot"):
        app = bot.construir_aplicacion(vacia, almacen)
    assert "CHATS_AUTORIZADOS está vacío" in caplog.text and "make chat-id" in caplog.text
    falso = BotFalso()
    despachar(app, update_mensaje(falso, AUTORIZADO, "/ayuda"))
    assert falso.llamadas == []
    assert asyncio.run(bot.difundir(falso, vacia, "aviso")) == 0 and falso.llamadas == []


# =========================================================== CA4.2 ayuda ante lo desconocido
@pytest.mark.ca("CA4.2")
def test_comando_desconocido_o_texto_libre_devuelve_la_ayuda(app):
    texto = respuestas.ayuda("/inventado <b>")
    assert "<code>/inventado</code>" in texto
    assert all(f"/{comando}" in texto for comando, _, _ in respuestas.COMANDOS)
    assert "Solo entiendo comandos" in respuestas.ayuda("hola robot")
    falso = BotFalso()
    for entrada in ("/inventado", "/segurida", "/porque_abc", "hola robot"):
        despachar(app, update_mensaje(falso, AUTORIZADO, entrada))
    textos = falso.textos()
    assert len(textos) == 4 and all("/ayuda" in t and "/cita" in t for t in textos)
    assert any(isinstance(h, bot.MessageHandler) and h.callback is bot.cmd_desconocido for h in app.handlers[0])


# ============================================================ CA4.1 respuesta en < 3 s
@pytest.mark.ca("CA4.1")
def test_cada_respuesta_tarda_menos_de_3_s_con_cientos_de_elementos(lleno, ahora):
    from copiloto import applecare

    assert len(lleno.todos()) >= 300
    bot.precargar_modulos()                  # lo mismo que hace el bot al arrancar
    llamadas = {
        "/ayuda": lambda: respuestas.ayuda(),
        "/resumen": lambda: respuestas.resumen(lleno),
        "/seguridad": lambda: respuestas.seguridad(lleno),
        "/dispositivo": lambda: respuestas.dispositivo(lleno, "iphone"),
        "/tienda": lambda: respuestas.tienda(lleno, "parquesur", ahora=ahora),
        "/tienda madrid": lambda: respuestas.tienda(lleno, "madrid"),
        "/tienda (día)": lambda: respuestas.tienda(lleno, "parquesur mañana", ahora=ahora),
        "botón todas las sesiones": lambda: respuestas.sesiones(lleno, "parquesur", ahora=ahora),
        "/cita": lambda: respuestas.cita(lleno, "sol").qr_png,
        "/ac": lambda: applecare.inicio().texto,
        "/cmp": lambda: __import__("copiloto.comparar").comparar.inicio().texto,
    }
    for comando, llamada in llamadas.items():
        inicio = time.perf_counter()
        resultado = llamada()
        segundos = time.perf_counter() - inicio
        assert resultado, f"{comando} no devuelve nada"
        assert segundos < 3, f"{comando} tarda {segundos:.2f} s (CA4.1: menos de 3 s)"


@pytest.mark.ca("CA4.1")
def test_cada_comando_responde_por_telegram_en_menos_de_3_s(app):
    bot.precargar_modulos()
    for orden in ("/start", "/ayuda", "/resumen", "/seguridad", "/dispositivo mac", "/tienda sol",
                  "/tienda", "/tienda parquesur mañana", "/cita parquesur", "/ac", "/cmp"):
        falso = BotFalso()
        inicio = time.perf_counter()
        despachar(app, update_mensaje(falso, AUTORIZADO, orden))
        segundos = time.perf_counter() - inicio
        assert falso.visibles(), f"{orden} no responde"
        assert segundos < 3, f"{orden} tarda {segundos:.2f} s (CA4.1)"
        assert all(respuestas.largo(t) <= respuestas.LIMITE_MENSAJE for t in falso.textos())


# =================================================== CA1.4 y CA3.1 tareas programadas
@pytest.mark.ca("CA1.4", "CA3.1")
def test_la_jobqueue_programa_la_recogida_y_el_resumen_diario(app, config):
    tareas = {j.name: j.job.trigger for j in app.job_queue.jobs()}
    assert set(tareas) == {"recogida", "resumen_diario"}
    recogida = tareas["recogida"]
    assert recogida.interval == timedelta(minutes=config.intervalo_recogida_min)
    primera = (recogida.start_date - datetime.now(recogida.start_date.tzinfo)).total_seconds()
    assert 0 < primera <= bot.PRIMERA_RECOGIDA_S
    diario = tareas["resumen_diario"]
    campos = {campo.name: str(campo) for campo in diario.fields}
    assert (campos["hour"], campos["minute"]) == ("8", "30")
    assert str(diario.timezone) == config.zona_horaria


@pytest.mark.ca("CA1.4")
def test_la_recogida_programada_avisa_al_momento_de_las_alertas(app, lleno, config, monkeypatch):
    from copiloto import recogida

    cambio = Elemento(fuente="tiendas", id_externo="horario:parquesur:2026-12-24",
                      titulo="Parquesur: 24 dic, 10:00–18:00", url="https://www.apple.com/es/retail/parquesur/")
    id_tienda = lleno.guardar_elemento(cambio, "Otros", "tienda", {"fuente": "tiendas"})
    llamadas = []

    def recogida_falsa(almacen, fuentes, cfg):
        llamadas.append((almacen, fuentes, cfg))
        return recogida.InformeRecogida(nuevos=[1, id_tienda], alertas=[1, id_tienda])

    monkeypatch.setattr(recogida, "ejecutar_recogida", recogida_falsa)
    falso = BotFalso()
    asyncio.run(bot.tarea_recogida(contexto_de_tarea(app, falso)))
    assert llamadas == [(lleno, None, config)]
    (metodo, aviso), = falso.llamadas
    assert metodo == "send_message" and aviso["chat_id"] == AUTORIZADO
    texto = aviso["text"]
    assert "🔴 Seguridad" in texto and "🏬 Tiendas" in texto and "Parquesur: 24 dic" in texto
    assert "recomienda actualizar" in texto and "cambio de horario" in texto   # el color con su texto
    assert "/porque" not in texto                                                # comando retirado
    assert 'href="https://www.apple.com/es/retail/parquesur/"' in texto


@pytest.mark.ca("CA1.4")
def test_si_la_recogida_falla_el_bot_sigue_en_marcha(app, monkeypatch, caplog):
    from copiloto import recogida

    def sin_red(*args):
        raise ConnectionError("sin red")

    monkeypatch.setattr(recogida, "ejecutar_recogida", sin_red)
    falso = BotFalso()
    with caplog.at_level(logging.ERROR, logger="copiloto.bot"):
        asyncio.run(bot.tarea_recogida(contexto_de_tarea(app, falso)))
    assert falso.llamadas == [] and "La recogida ha fallado" in caplog.text


@pytest.mark.ca("CA3.1", "CA3.2")
def test_el_resumen_diario_es_un_mensaje_y_despues_sin_cambios_o_nada(almacen, config):
    from copiloto import clasificador, trazas

    for e in (Elemento("noticias", "n1", "Apple abre una tienda nueva", fecha="2026-12-11"),
              Elemento("seguridad", "s1", "About the security content of iOS 26.2", fecha="2026-12-10")):
        c = clasificador.clasificar(e)
        almacen.guardar_elemento(e, c.familia, c.prioridad, trazas.construir_traza(e, c))
    app = bot.construir_aplicacion(config, almacen)

    def ejecutar(cfg: Config) -> list[tuple[str, dict[str, Any]]]:
        falso = BotFalso()
        asyncio.run(bot.tarea_resumen(contexto_de_tarea(app, falso, config=cfg)))
        return falso.llamadas

    (_, mensaje), = ejecutar(config)                       # CA3.1: un único mensaje
    assert mensaje["chat_id"] == AUTORIZADO
    assert mensaje["text"].index("iOS 26.2") < mensaje["text"].index("tienda nueva")    # 🔴 antes que ⚪
    (_, mensaje), = ejecutar(config)                       # CA3.2: sin novedades → «Sin cambios»…
    assert "Sin cambios" in mensaje["text"]
    assert ejecutar(replace(config, resumen_sin_cambios=False)) == []                   # … o nada


# ============================================================== R1b tiendas y sesiones
@pytest.mark.ca("CA1b.2")
def test_tienda_muestra_el_horario_y_las_proximas_sesiones(lleno, ahora):
    texto = respuestas.tienda(lleno, "parquesur", ahora=ahora)
    assert "Parquesur" in texto and "Leganés" in texto
    assert "10:00–22:00" in texto and "24 dic" in texto              # horario, con el día especial
    assert "Próximas sesiones" in texto and "Retratos con iPhone" in texto
    assert "Sesión de ayer" not in texto and "Sesión lejana" not in texto
    assert "/tienda parquesur mañana" in texto and "/sesiones" not in texto
    assert respuestas.botones_tienda(lleno, "parquesur") == [[("🎓 Todas las sesiones (14 días)", "ses|parquesur")]]
    assert "no publica sesiones" in respuestas.tienda(lleno, "colon", ahora=ahora)


@pytest.mark.ca("CA1b.3")
def test_filtro_de_tiendas_madrid_o_toda_espana(app, lleno):
    madrid, espana = respuestas.tienda(lleno, "madrid"), respuestas.tienda(lleno, "toda España")
    assert "Xanadú" in madrid and "Colón" not in madrid
    assert "Xanadú" in espana and "Colón" in espana
    falso = BotFalso()
    despachar(app, update_mensaje(falso, AUTORIZADO, "/tienda"))    # sin nombre: lista y botones
    (_, lista), = falso.visibles()
    assert "Colón" in lista["text"]
    assert datos_botones(lista) == ["tiendas|madrid", "tiendas|espana"]
    despachar(app, update_boton(falso, AUTORIZADO, "tiendas|madrid"))  # el botón cambia la lista
    metodo, editado = falso.visibles()[-1]
    assert metodo == "edit_message_text"
    assert "Xanadú" in editado["text"] and "Colón" not in editado["text"]


@pytest.mark.ca("CA1b.4")
def test_sesiones_de_los_proximos_14_dias(app, lleno, ahora):
    texto = respuestas.sesiones(lleno, "parquesur", ahora=ahora)
    assert "Retratos con iPhone" in texto and "Arte 13" in texto       # mañana y dentro de 13 días
    assert "Sesión de ayer" not in texto and "Sesión lejana" not in texto
    assert "<b>11:00</b> Retratos con iPhone" in texto                  # hora y título
    assert "Descripción de Retratos con iPhone" in texto                # descripción breve
    assert texto.count("📅") >= 13                                      # agrupadas por día
    falso = BotFalso()                                  # botón de /tienda, por Telegram, troceado
    despachar(app, update_boton(falso, AUTORIZADO, "ses|parquesur"))
    assert "Arte 13" in "".join(falso.textos())
    assert all(respuestas.largo(t) <= respuestas.LIMITE_MENSAJE for t in falso.textos())


@pytest.mark.ca("CA1b.4")
def test_tienda_con_dia_muestra_horario_y_sesiones_de_ese_dia(app, lleno, ahora):
    manana = ahora.date() + timedelta(days=1)
    for dia in ("mañana", "manana", manana.isoformat(), f"{manana.day}/{manana.month}"):
        texto = respuestas.tienda(lleno, f"parquesur {dia}", ahora=ahora)
        assert "10:00–22:00" in texto, dia                                   # horario
        assert "Retratos con iPhone" in texto and "Arte 1" in texto and "Música 2" not in texto, dia
        assert "Descripción de Retratos con iPhone" in texto, dia
        assert respuestas.botones_tienda(lleno, f"parquesur {dia}") == [], dia
    assert "No entiendo el día" in respuestas.tienda(lleno, "parquesur 31/02", ahora=ahora)
    assert "No hay sesiones" in respuestas.tienda(lleno, "colon hoy", ahora=ahora)
    falso = BotFalso()                                      # por Telegram, el mismo texto
    despachar(app, update_mensaje(falso, AUTORIZADO, "/tienda parquesur mañana"))
    assert "Retratos con iPhone" in "".join(falso.textos())


def test_interpretar_dia():
    hoy = date(2026, 12, 28)
    assert respuestas.interpretar_dia("hoy", hoy) == hoy
    assert respuestas.interpretar_dia("Mañana", hoy) == date(2026, 12, 29)
    assert respuestas.interpretar_dia("2027-01-05", hoy) == date(2027, 1, 5)
    assert respuestas.interpretar_dia("02/01", hoy) == date(2027, 1, 2)       # enero que viene
    assert respuestas.interpretar_dia("20/12", hoy) == date(2026, 12, 20)
    assert respuestas.interpretar_dia("30/02", hoy) is None
    assert respuestas.interpretar_dia("parquesur", hoy) is None


# ======================================================================= R1c cita
@pytest.mark.ca("CA1c.1", "CA1c.6", "CA1c.5")
def test_cita_envia_la_guia_antes_que_el_qr(app, lleno):
    falso = BotFalso()
    despachar(app, update_mensaje(falso, AUTORIZADO, "/cita sol"))
    assert [m for m, _ in falso.visibles()] == ["send_message", "send_photo"]    # texto antes que foto
    (_, guia), (_, foto) = falso.visibles()
    assert "900 812 703" in guia["text"] and "Realizar una reserva" in guia["text"]
    assert "10:00–22:00" in guia["text"]                                          # horario actual
    assert guia["text"].index("900 812 703") < guia["text"].index("QR")          # la llamada, primero
    assert datos_botones(guia) == ["ac"]                                          # 🛡️ Orientación AppleCare+
    assert foto["photo"].startswith(b"\x89PNG") and respuestas.largo(foto["caption"]) < 200
    assert lleno.contadores("cita") == {"puertadelsol": 1}                       # CA1c.5: solo un contador


@pytest.mark.ca("CA1c.6")
def test_boton_guia_de_cita_pide_la_tienda_y_mantiene_el_orden(app, lleno):
    falso = BotFalso()
    despachar(app, update_boton(falso, AUTORIZADO, "cita"))                       # desde AppleCare+
    (_, pregunta), = falso.visibles()
    assert "cita|parquesur" in datos_botones(pregunta)
    falso = BotFalso()
    despachar(app, update_boton(falso, AUTORIZADO, "cita|parquesur"))
    assert [m for m, _ in falso.visibles()] == ["send_message", "send_photo"]
    assert "900 812 703" in falso.textos()[0]
    assert lleno.contadores("cita") == {"parquesur": 1}


@pytest.mark.ca("CA1c.3")
def test_cita_de_una_tienda_que_no_existe_muestra_las_validas(app, lleno):
    guia = respuestas.cita(lleno, "Narnia")
    assert guia.qr_png is None and "Narnia" in guia.texto
    assert all(nombre in guia.texto for _, nombre, _, _ in TIENDAS)
    falso = BotFalso()
    despachar(app, update_mensaje(falso, AUTORIZADO, "/cita Narnia"))
    assert [m for m, _ in falso.visibles()] == ["send_message"] and lleno.contadores("cita") == {}
    falso = BotFalso()
    despachar(app, update_mensaje(falso, AUTORIZADO, "/cita"))                   # sin tienda: la pide
    (_, pregunta), = falso.visibles()
    assert len(datos_botones(pregunta)) == len(TIENDAS)


# ================================================================ R1d AppleCare+
@pytest.mark.ca("CA1d.4")
def test_flujo_applecare_con_botones_que_solo_cuenta_el_tipo(app, lleno):
    falso = BotFalso()
    despachar(app, update_mensaje(falso, AUTORIZADO, "/ac"))
    _, inicio = falso.visibles()[-1]
    assert "AppleCare+" in inicio["text"] and "ac|c=nosabe" in datos_botones(inicio)
    # Sí → iPhone → daño accidental: el resultado sustituye a la pregunta en el mismo mensaje
    despachar(app, update_boton(falso, AUTORIZADO, "ac|c=si|d=iphone|s=dano"))
    metodo, resultado = falso.visibles()[-1]
    assert metodo == "edit_message_text" and "🟢" in resultado["text"]
    assert "acpq|6" in datos_botones(resultado)
    assert lleno.contadores("ac") == {"ssr": 1}
    # "No lo sabe": foto con el QR de checkcoverage y otra vez la pregunta
    despachar(app, update_boton(falso, AUTORIZADO, "ac|c=nosabe"))
    metodo, foto = falso.visibles()[-1] if falso.visibles()[-1][0] == "send_photo" else falso.visibles()[-2]
    assert metodo == "send_photo" and foto["photo"].startswith(b"\x89PNG")
    assert any("ac|c=sigue" in datos_botones(k) for _, k in falso.visibles())
    # El botón de AppleCare+ de la guía de cita abre un mensaje nuevo: la guía no se borra
    despachar(app, update_boton(falso, AUTORIZADO, "ac"))
    assert falso.visibles()[-1][0] == "send_message"
    assert lleno.contadores("ac") == {"ssr": 1}


@pytest.mark.ca("CA1d.3")
def test_porque_de_una_regla_de_applecare(app, lleno):
    falso = BotFalso()
    despachar(app, update_boton(falso, AUTORIZADO, "acpq|6"))
    assert "Regla 6" in falso.textos()[-1]
    assert "Regla 3" in respuestas.porque(lleno, "ac3")
    assert "Regla 8" in respuestas.porque(lleno, "ac8")      # la regla por defecto también se explica
    assert "ac1 a ac8" in respuestas.porque(lleno, "ac9")


# ============================================ comandos retirados el 13 dic (v1.2)
@pytest.mark.ca("CA4.2")
def test_porque_stats_y_sesiones_ya_no_son_comandos(app):
    nombres = {c for c, _, _ in respuestas.COMANDOS}
    assert not nombres & {"porque", "stats", "sesiones"} and "cmp" in nombres
    falso = BotFalso()
    for orden in ("/porque 1", "/porque_1", "/stats", "/sesiones parquesur"):
        despachar(app, update_mensaje(falso, AUTORIZADO, orden))
    textos = falso.textos()
    assert len(textos) == 4 and all("No conozco el comando" in t for t in textos)


# =============================================================== otros comandos
@pytest.mark.ca("CA4.1")
def test_seguridad_y_dispositivo_escapan_el_html_de_las_fuentes(lleno):
    seguridad = respuestas.seguridad(lleno)
    assert seguridad.count("🔴 Seguridad:") >= respuestas.LIMITE_LISTA and "/porque" not in seguridad
    ipad = respuestas.dispositivo(lleno, "iPad")
    assert "&lt;b&gt;" in ipad and "<b>0</b>" not in ipad                       # datos externos escapados
    assert respuestas.normalizar_familia("apple watch") == "Watch"
    assert respuestas.normalizar_familia("iphone 17 pro") == "iPhone"
    assert "No conozco la familia" in respuestas.dispositivo(lleno, "tostadora")


def test_mensajes_en_html_y_sin_vista_previa(app):
    assert app.bot.defaults.parse_mode == "HTML"
    assert app.bot.defaults.link_preview_options.is_disabled


def test_trocear_respeta_el_limite_de_telegram_sin_partir_lineas():
    lineas = [f"• <b>Línea {i}</b> con un texto de prueba 🍎" for i in range(400)]
    trozos = respuestas.trocear("\n".join(lineas))
    assert len(trozos) > 1 and all(respuestas.largo(t) <= respuestas.LIMITE_MENSAJE for t in trozos)
    assert "\n".join(trozos).split("\n") == lineas


# ========================================================= __main__ y CA7.1 en el log
@pytest.mark.ca("CA7.1")
def test_el_log_y_los_errores_nunca_muestran_el_token():
    token = "555555:" + "Qw" * 18              # token falso, generado aquí
    formato = principal.FormatoSinToken(token)
    registro = logging.LogRecord("httpx", logging.INFO, __file__, 1,
                                 "POST https://api.telegram.org/bot%s/getUpdates", (token,), None)
    linea = formato.format(registro)
    assert token not in linea and "<TOKEN>" in linea
    assert token not in principal.ocultar(f"Max retries exceeded with url: /bot{token}/getUpdates", token)


def test_chat_id_muestra_solo_el_id_el_tipo_y_el_nombre():
    updates = [
        {"update_id": 1, "message": {"chat": {"id": 42, "type": "private", "first_name": "Ana",
                                              "last_name": "López", "username": "ana"}, "text": "/start"}},
        {"update_id": 2, "message": {"chat": {"id": 42, "type": "private", "first_name": "Ana"}, "text": "hola"}},
        {"update_id": 3, "my_chat_member": {"chat": {"id": -100, "type": "group", "title": "Tienda Sol"}}},
        {"update_id": 4, "callback_query": {"id": "x", "message": {"chat": {"id": 7, "type": "private",
                                                                            "username": "solo_alias"}}}},
    ]
    assert principal.chats_de_updates(updates) == [
        {"id": 42, "tipo": "private", "nombre": "Ana López"},
        {"id": -100, "tipo": "group", "nombre": "Tienda Sol"},
        {"id": 7, "tipo": "private", "nombre": "@solo_alias"},
    ]


def test_linea_de_ordenes(capsys, lleno):
    from copiloto.recogida import InformeRecogida

    assert principal.main(["inventada"]) == 2
    assert "Uso: python -m copiloto" in capsys.readouterr().err
    assert principal.main(["--ayuda"]) == 0 and "chat-id" in capsys.readouterr().out
    informe = InformeRecogida(nuevos=[1, 2], alertas=[1], errores={"noticias": "Timeout: 20 s"},
                              por_fuente={"seguridad": 5, "noticias": 0})
    texto = principal.texto_informe(informe, lleno)
    assert "seguridad" in texto and "🔴 [1]" in texto and "noticias: Timeout" in texto
    assert principal.token_valido(TOKEN_PRUEBA) and not principal.token_valido("pon-aqui-el-token")


# ====================================================== CA8.2 y CA7.1: el zip de la entrega
def _empaquetar() -> ModuleType:
    """Carga scripts/empaquetar.py como módulo (scripts/ no es un paquete)."""
    ruta = RAIZ / "scripts" / "empaquetar.py"
    spec = importlib.util.spec_from_file_location("empaquetar", ruta)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


def pdf_falso(ruta: Path, paginas: int) -> Path:
    """PDF mínimo con `paginas` objetos de página (basta para contar páginas sin dependencias)."""
    ruta.write_bytes(b"%PDF-1.4\n" + b"".join(b"%d 0 obj << /Type /Page >> endobj\n" % i for i in range(paginas))
                     + b"99 0 obj << /Type /Pages /Count %d >> endobj\n" % paginas)
    return ruta


@pytest.fixture
def proyecto(tmp_path, monkeypatch):
    """Proyecto de prueba: código, `.env` con un token falso y `datos/` con la BD."""
    monkeypatch.delenv("TELEGRAM_TOKEN", raising=False)
    token = "987654321:" + "Zx" * 20                     # token falso, generado aquí
    raiz = tmp_path / "robot"
    (raiz / "copiloto").mkdir(parents=True)
    (raiz / "copiloto" / "bot.py").write_text("print('hola')\n")
    (raiz / "README.md").write_text("# Robot\n")
    (raiz / ".env.ejemplo").write_text("TELEGRAM_TOKEN=pon-aqui-el-token\n")
    (raiz / ".env").write_text(f"TELEGRAM_TOKEN={token}\n")
    (raiz / "datos").mkdir()
    (raiz / "datos" / "copiloto.db").write_bytes(b"SQLite format 3")
    (raiz / ".gitignore").write_text(".env\ndatos/\nentrega/\n")
    return raiz, token


@pytest.mark.ca("CA8.2", "CA7.1")
def test_empaquetar_rechaza_env_datos_y_venv():
    emp = _empaquetar()
    rutas = [".env", "datos/copiloto.db", ".venv/bin/python", "entrega/viejo.zip", "copiloto/bot.py",
             ".env.ejemplo", "tests/datos/etiquetado_ingeniero.csv", "config/.env"]
    problemas = emp.rutas_prohibidas(rutas)
    assert [p.split(":")[0] for p in problemas] == [".env", "datos/copiloto.db", ".venv/bin/python",
                                                    "entrega/viejo.zip", "config/.env"]


@pytest.mark.ca("CA7.1")
def test_empaquetar_rechaza_un_archivo_que_contiene_el_token(proyecto):
    emp = _empaquetar()
    raiz, token = proyecto
    assert emp.leer_secretos(raiz / ".env") == [token]
    (raiz / "notas.txt").write_text(f"token del bot: {token}\n")
    destino = raiz / "entrega" / "prueba.zip"
    with pytest.raises(emp.EntregaInsegura) as error:
        emp.empaquetar(raiz, destino, memoria=pdf_falso(raiz.parent / "memoria.pdf", 4),
                       rutas=["README.md", "notas.txt"])
    assert error.value.problemas == ["notas.txt: contiene el token de Telegram (CA7.1)"]
    assert token not in str(error.value) and not destino.exists()


@pytest.mark.ca("CA8.2", "CA7.1")
def test_empaquetar_con_git_entrega_codigo_y_memoria_sin_env_ni_datos(proyecto):
    if shutil.which("git") is None:
        pytest.skip("git no está instalado")
    emp = _empaquetar()
    raiz, token = proyecto
    subprocess.run(["git", "init", "-q", str(raiz)], check=True)
    (raiz / "docs").mkdir()
    (raiz / "docs" / "ADMINISTRACION.md").write_text("# Guía del administrador\n")   # solo repositorio
    memoria = pdf_falso(raiz.parent / "memoria-academica.pdf", 4)
    destino = raiz / "entrega" / "practica2.zip"
    ruta, avisos = emp.empaquetar(raiz, destino, memoria=memoria)
    with zipfile.ZipFile(ruta) as zz:
        nombres = set(zz.namelist())
        contenido = b"".join(zz.read(n) for n in nombres)
    carpeta = emp.NOMBRE
    codigo = f"{carpeta}/{emp.CODIGO}"
    assert {f"{codigo}/copiloto/bot.py", f"{codigo}/.env.ejemplo", f"{carpeta}/{emp.nombre_memoria()}"} <= nombres
    assert emp.CODIGO == "Codigo-Fuente"
    assert f"{codigo}/docs/ADMINISTRACION.md" not in nombres                  # no entra en la entrega
    assert emp.nombre_memoria() == "memoria-Enrique_Revueltas_Magdalena(BT0085).pdf"
    assert avisos == [] or all("Git" in a for a in avisos)
    assert not any(n.endswith("/.env") or "/datos/" in n for n in nombres)
    assert token.encode() not in contenido
    # Si alguien sube .env a Git por error, no hay entrega y no queda ningún zip
    subprocess.run(["git", "-C", str(raiz), "add", "-f", ".env"], check=True)
    with pytest.raises(emp.EntregaInsegura):
        emp.empaquetar(raiz, destino, memoria=memoria)
    assert not destino.exists()


@pytest.mark.ca("CA8.2")
def test_empaquetar_exige_memoria_pdf_de_3_a_5_paginas(tmp_path):
    """El enunciado pide la memoria en un .pdf de 3 a 5 páginas: sin ella no hay entrega."""
    emp = _empaquetar()
    problemas, _ = emp.revisar_memoria(tmp_path / "no-existe.pdf")
    assert problemas and "falta la memoria" in problemas[0]
    (tmp_path / "memoria.docx").write_bytes(b"PK no es un PDF")
    assert "no es un archivo PDF" in emp.revisar_memoria(tmp_path / "memoria.docx")[0][0]
    for paginas, valida in ((2, False), (3, True), (5, True), (6, False)):
        problemas, avisos = emp.revisar_memoria(pdf_falso(tmp_path / f"m{paginas}.pdf", paginas))
        assert (problemas == []) is valida and avisos == []
    problemas, avisos = emp.revisar_memoria(pdf_falso(tmp_path / "comprimido.pdf", 0))
    assert problemas == [] and "comprueba a mano" in avisos[0]          # no se puede contar: avisa


@pytest.mark.ca("CA8.2")
def test_empaquetar_detecta_codigo_que_gitignore_deja_fuera(proyecto):
    """Fallo real del 13 dic: la regla `datos/` excluía también `tests/datos/` del zip."""
    if shutil.which("git") is None:
        pytest.skip("git no está instalado")
    emp = _empaquetar()
    raiz, _ = proyecto
    subprocess.run(["git", "init", "-q", str(raiz)], check=True)
    (raiz / ".gitignore").write_text(".env\ndatos/\nentrega/\n__pycache__/\n")   # la regla del fallo
    (raiz / "tests" / "datos").mkdir(parents=True)
    (raiz / "tests" / "datos" / "etiquetado.csv").write_text("fuente,titulo\n")
    (raiz / "tests" / "__pycache__").mkdir()
    (raiz / "tests" / "__pycache__" / "x.pyc").write_bytes(b"\0")
    assert emp.codigo_ignorado(raiz) == ["tests/datos/etiquetado.csv"]       # la caché no cuenta
    with pytest.raises(emp.EntregaInsegura) as error:
        emp.empaquetar(raiz, raiz / "entrega" / "p.zip", memoria=pdf_falso(raiz.parent / "m.pdf", 4))
    assert error.value.problemas[0].startswith("tests/datos/etiquetado.csv: .gitignore lo deja fuera")
    (raiz / ".gitignore").write_text(".env\n/datos/\nentrega/\n__pycache__/\n")   # la regla correcta
    assert emp.codigo_ignorado(raiz) == []


@pytest.mark.ca("CA8.2")
def test_probar_zip_ejecuta_los_tests_del_zip_descomprimido(tmp_path):
    """`make zip` prueba el zip como lo recibe el profesor: si sus tests fallan, no hay entrega."""
    emp = _empaquetar()
    for nombre, cuerpo, esperado in (("bien", "assert 1 + 1 == 2", True), ("mal", "assert 1 + 1 == 3", False)):
        destino = tmp_path / f"{nombre}.zip"
        with zipfile.ZipFile(destino, "w") as zz:
            zz.writestr(f"{nombre}/{emp.CODIGO}/test_minimo.py", f"def test_minimo():\n    {cuerpo}\n")
        correcto, salida = emp.probar_zip(destino, carpeta=nombre)
        assert correcto is esperado and ("1 passed" in salida if esperado else "1 failed" in salida)
