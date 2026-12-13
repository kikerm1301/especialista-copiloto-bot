"""Bot de Telegram: la acción del robot hacia el especialista (R4, R3, R7).

Ciclo percepción–decisión–acción (Tema 4):
1. La JobQueue (APScheduler) lanza la recogida cada `INTERVALO_RECOGIDA_MIN` minutos:
   percepción (fuentes) y decisión (clasificador) dentro de `recogida.ejecutar_recogida`.
2. Acción: el bot avisa al momento de las alertas 🔴/🏬, envía el resumen diario y responde
   a los comandos del especialista.

Programación asíncrona: python-telegram-bot 22 funciona sobre asyncio. La recogida (red) y
las respuestas (SQLite, QR, gráfica) van a un hilo con `asyncio.to_thread`: el bucle de
eventos nunca se bloquea y el bot sigue atendiendo mientras el robot recoge datos.

Seguridad (CA7.2): el mismo filtro de chats autorizados está en todos los handlers, y un
guardián (grupo -1) corta y registra en el log los updates de chats no autorizados.

Este módulo es fino: los textos salen de `respuestas.py` y de los módulos de atención al
cliente (`applecare`); aquí solo se decide qué enviar y cómo (texto, foto, botones).
"""
from __future__ import annotations

import asyncio
import importlib
import logging
from datetime import time as Hora
from typing import Any, Callable, Iterable
from zoneinfo import ZoneInfo

from telegram import BotCommand, InlineKeyboardButton, InlineKeyboardMarkup, LinkPreviewOptions, Update
from telegram.constants import ChatAction, ParseMode
from telegram.error import BadRequest, NetworkError, TelegramError
from telegram.ext import (
    Application,
    ApplicationHandlerStop,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    Defaults,
    JobQueue,
    MessageHandler,
    TypeHandler,
    filters,
)

from . import respuestas
from .almacen import Almacen
from .config import Config

log = logging.getLogger(__name__)

PRIMERA_RECOGIDA_S = 10                         # CA1.4: primera recogida 10 s después de arrancar
MODULOS_PRECARGA = ("cita", "applecare", "trazas", "resumen", "comparar")
Contexto = ContextTypes.DEFAULT_TYPE


# ===================================================================== seguridad (CA7.2)
class FiltroChatsAutorizados(filters.UpdateFilter):
    """Deja pasar solo los updates de los chats de `CHATS_AUTORIZADOS` (CA7.2).

    `filters.Chat` de PTB solo mira mensajes; este filtro mira el chat de cualquier update:
    mensajes, comandos y pulsaciones de botones. Con la lista vacía no pasa nadie.
    """

    def __init__(self, chats: Iterable[int]) -> None:
        super().__init__(name="chats_autorizados")
        self.chats = frozenset(chats)

    def check_update(self, update: Update) -> bool:     # vale para cualquier tipo de update
        return self.filter(update)

    def filter(self, update: Update) -> bool:
        chat = getattr(update, "effective_chat", None)
        return chat is not None and chat.id in self.chats


class BotonHandler(CallbackQueryHandler):
    """`CallbackQueryHandler` con filtro: PTB no admite `filters` en los botones."""

    def __init__(self, callback: Callable, pattern: str | None, filtro: FiltroChatsAutorizados) -> None:
        super().__init__(callback, pattern=pattern)
        self.filters = filtro

    def check_update(self, update: object) -> Any:
        if not isinstance(update, Update) or not self.filters.check_update(update):
            return None
        return super().check_update(update)


class Guardian(TypeHandler):
    """Grupo -1: corta y registra en el log cualquier update de un chat no autorizado."""

    def __init__(self, filtro: FiltroChatsAutorizados) -> None:
        super().__init__(Update, self._cortar)
        self.filtro = filtro

    def check_update(self, update: object) -> bool:
        return bool(super().check_update(update)) and not self.filtro.check_update(update)

    async def _cortar(self, update: Update, context: Contexto) -> None:
        chat = update.effective_chat
        if chat is not None:
            log.warning("Update del chat %s (%s), que no está autorizado: no respondo (CA7.2).",
                        chat.id, chat.type)
        raise ApplicationHandlerStop        # ningún otro handler ve este update


# ======================================================================== envío
def teclado(botones: respuestas.Botones | None) -> InlineKeyboardMarkup | None:
    """Filas de (etiqueta, callback_data) → teclado de botones de Telegram.

    Un dato que empieza por «url:» es un botón de enlace (abre la web, no llama al bot)."""
    if not botones:
        return None

    def boton(etiqueta: str, datos: str) -> InlineKeyboardButton:
        if datos.startswith("url:"):
            return InlineKeyboardButton(etiqueta, url=datos[4:])
        return InlineKeyboardButton(etiqueta, callback_data=datos)

    return InlineKeyboardMarkup([[boton(e, d) for e, d in fila] for fila in botones])


async def enviar_texto(chat: Any, texto: str, botones: respuestas.Botones | None = None) -> None:
    """Envía un texto HTML; si pasa de 4096 caracteres, en varios mensajes. Los botones van en el último."""
    trozos = respuestas.trocear(texto) or ["…"]
    for i, trozo in enumerate(trozos):
        ultimo = i == len(trozos) - 1
        await chat.send_message(trozo, reply_markup=teclado(botones) if ultimo else None)


async def enviar_foto_y_texto(
    chat: Any, foto: bytes, texto: str, botones: respuestas.Botones | None, pie_corto: str
) -> None:
    """Foto y, debajo, el texto con sus botones: en el pie si cabe (1024 caracteres); si no, aparte."""
    if respuestas.cabe_en_pie(texto):
        await chat.send_photo(foto, caption=texto, reply_markup=teclado(botones))
    else:
        await chat.send_photo(foto, caption=pie_corto)
        await enviar_texto(chat, texto, botones)


async def editar_o_enviar(update: Update, texto: str, botones: respuestas.Botones | None = None) -> None:
    """Tras pulsar un botón, cambia el texto de ese mensaje (el flujo sigue en el mismo sitio).

    Si no se puede (el mensaje es una foto o el texto es largo), envía un mensaje nuevo.
    """
    consulta = update.callback_query
    mensaje = consulta.message if consulta else None
    if mensaje is not None and getattr(mensaje, "text", None) and respuestas.largo(texto) <= respuestas.LIMITE_MENSAJE:
        try:
            await consulta.edit_message_text(texto, reply_markup=teclado(botones))
            return
        except BadRequest as exc:
            if "not modified" in str(exc).lower():      # el usuario pulsó el mismo botón otra vez
                return
            log.info("No pude editar el mensaje (%s): envío uno nuevo.", exc)
    await enviar_texto(update.effective_chat, texto, botones)


async def difundir(bot: Any, config: Config, texto: str) -> int:
    """Envía un texto a todos los chats autorizados. Devuelve a cuántos chats llegó."""
    if not config.chats_autorizados:
        log.warning("No hay chats autorizados: el aviso no llega a nadie (ejecuta make chat-id).")
        return 0
    enviados = 0
    for chat_id in sorted(config.chats_autorizados):
        try:
            for trozo in respuestas.trocear(texto):
                await bot.send_message(chat_id=chat_id, text=trozo)
            enviados += 1
        except TelegramError as exc:
            log.warning("No pude enviar el aviso al chat %s: %s", chat_id, exc)
    return enviados


async def _calcular(funcion: Callable, *args: Any, **kwargs: Any) -> Any:
    """Ejecuta una función en un hilo: si la recogida usa SQLite, el bot no se congela."""
    return await asyncio.to_thread(funcion, *args, **kwargs)


def _almacen(context: Contexto) -> Almacen:
    return context.bot_data["almacen"]


def _argumentos(context: Contexto) -> str:
    return " ".join(context.args or [])


# ===================================================================== comandos (R4)
async def cmd_ayuda(update: Update, context: Contexto) -> None:
    """/start y /ayuda."""
    await enviar_texto(update.effective_chat, respuestas.ayuda())


async def cmd_desconocido(update: Update, context: Contexto) -> None:
    """Comando desconocido o mal escrito → ayuda, sin error (CA4.2)."""
    await enviar_texto(update.effective_chat, respuestas.ayuda(update.effective_message.text or "/"))


async def cmd_texto_libre(update: Update, context: Contexto) -> None:
    """Texto libre → ayuda (CA4.2)."""
    await enviar_texto(update.effective_chat, respuestas.ayuda(update.effective_message.text or ""))


async def cmd_resumen(update: Update, context: Contexto) -> None:
    await enviar_texto(update.effective_chat, await _calcular(respuestas.resumen, _almacen(context)))


async def cmd_seguridad(update: Update, context: Contexto) -> None:
    await enviar_texto(update.effective_chat, await _calcular(respuestas.seguridad, _almacen(context)))


async def cmd_dispositivo(update: Update, context: Contexto) -> None:
    """/dispositivo <familia>. Sin familia (o si no existe): un botón por familia."""
    familia = _argumentos(context)
    texto = await _calcular(respuestas.dispositivo, _almacen(context), familia)
    sin_familia = respuestas.normalizar_familia(familia) is None
    await enviar_texto(update.effective_chat, texto, respuestas.botones_familias() if sin_familia else None)


async def cmd_tienda(update: Update, context: Contexto) -> None:
    """/tienda <nombre | madrid | españa> [día]: horario y sesiones. Sin nombre: lista con botones (CA1b.3)."""
    almacen, texto = _almacen(context), _argumentos(context)
    respuesta = await _calcular(respuestas.tienda, almacen, texto)
    botones = await _calcular(respuestas.botones_tienda, almacen, texto)
    await enviar_texto(update.effective_chat, respuesta, botones)


async def cmd_cita(update: Update, context: Contexto) -> None:
    """/cita <tienda>: QR + guía para el cliente + botón de orientación AppleCare+ (R1c)."""
    await _guia_cita(update, _almacen(context), _argumentos(context))


async def _guia_cita(update: Update, almacen: Almacen, texto: str) -> None:
    chat = update.effective_chat
    guia = await _calcular(respuestas.cita, almacen, texto)
    if guia.qr_png is None:             # falta la tienda o no existe: lista de tiendas (CA1c.3)
        await enviar_texto(chat, guia.texto, await _calcular(respuestas.botones_tiendas, almacen, "cita"))
        return
    await _calcular(almacen.incrementar, "cita", guia.slug)      # CA1c.5: solo un contador por tienda
    # CA1c.6: el teléfono se ve ANTES que el QR. Telegram pinta la foto encima de su pie, así que
    # la guía va primero en su propio mensaje (con el botón de AppleCare+) y el QR después.
    await enviar_texto(chat, guia.texto, respuestas.BOTON_APPLECARE)
    await chat.send_photo(guia.qr_png, caption=respuestas.PIE_QR_CITA)


async def cmd_ac(update: Update, context: Contexto) -> None:
    """/ac: flujo guiado de AppleCare+ (R1d)."""
    from . import applecare
    await _mostrar_paso(update, context, applecare.inicio(), editar=False)


async def _mostrar_paso(update: Update, context: Contexto, paso: Any, editar: bool) -> None:
    """Muestra un paso del flujo AppleCare+: texto, botones y, si lo trae, un QR."""
    resultado = getattr(paso, "resultado", None)
    if resultado is not None:           # CA1d.4: solo se cuenta el tipo de resultado
        await _calcular(_almacen(context).incrementar, "ac", resultado.tipo)
    qr = getattr(paso, "qr_png", None)
    if qr:                              # "No lo sabe": QR de checkcoverage y debajo la pregunta otra vez
        await enviar_foto_y_texto(update.effective_chat, qr, paso.texto, paso.botones, respuestas.PIE_QR_COBERTURA)
    elif editar:
        await editar_o_enviar(update, paso.texto, paso.botones)
    else:
        await enviar_texto(update.effective_chat, paso.texto, paso.botones)


async def cmd_cmp(update: Update, context: Contexto) -> None:
    """/cmp: comparar dos modelos en la web de Apple (producto → modelo → modelo → enlace)."""
    from . import comparar
    paso = comparar.inicio()
    await enviar_texto(update.effective_chat, paso.texto, paso.botones)


# ====================================================================== botones
async def boton_applecare(update: Update, context: Contexto) -> None:
    """Botones `ac` y `ac|…` del flujo AppleCare+ (el estado viaja en callback_data)."""
    consulta = update.callback_query
    await consulta.answer()
    from . import applecare
    if consulta.data == "ac":           # empieza el flujo: mensaje nuevo (la guía de cita no se borra)
        await _mostrar_paso(update, context, applecare.inicio(), editar=False)
        return
    # `siguiente` nunca lanza excepciones: un callback_data inválido devuelve el primer paso.
    await _mostrar_paso(update, context, applecare.siguiente(consulta.data), editar=True)


async def boton_porque_ac(update: Update, context: Contexto) -> None:
    """Botón «❓ ¿Por qué?» de un resultado de AppleCare+ (`acpq|n`, CA1d.3)."""
    consulta = update.callback_query
    await consulta.answer()
    numero = consulta.data.split("|", 1)[1]
    await enviar_texto(update.effective_chat, await _calcular(respuestas.porque, _almacen(context), f"ac{numero}"))


async def boton_comparar(update: Update, context: Contexto) -> None:
    """Botones `cmp…` de /cmp: el estado viaja en callback_data; la lista de modelos se descarga
    de apple.com la primera vez y queda en memoria (por eso va en un hilo)."""
    consulta = update.callback_query
    await consulta.answer()
    from . import comparar
    paso = await _calcular(comparar.siguiente, consulta.data)
    await editar_o_enviar(update, paso.texto, paso.botones)


async def boton_cita(update: Update, context: Contexto) -> None:
    """Botón «📅 Guía de cita» de AppleCare+: pide la tienda."""
    await update.callback_query.answer()
    await _guia_cita(update, _almacen(context), "")


async def boton_cita_tienda(update: Update, context: Contexto) -> None:
    """Botón `cita|<slug>`: la guía de cita de esa tienda."""
    consulta = update.callback_query
    await consulta.answer()
    await _guia_cita(update, _almacen(context), consulta.data.split("|", 1)[1])


async def boton_sesiones(update: Update, context: Contexto) -> None:
    """Botón `ses|<slug>`: sesiones de los próximos 14 días de esa tienda."""
    consulta = update.callback_query
    await consulta.answer()
    texto = await _calcular(respuestas.sesiones, _almacen(context), consulta.data.split("|", 1)[1])
    await enviar_texto(update.effective_chat, texto)


async def boton_filtro_tiendas(update: Update, context: Contexto) -> None:
    """Botones «Madrid» / «Toda España» de /tienda (CA1b.3): cambian la lista en el mismo mensaje."""
    consulta = update.callback_query
    await consulta.answer()
    texto = await _calcular(respuestas.lista_tiendas, _almacen(context), consulta.data.endswith("madrid"))
    await editar_o_enviar(update, texto, respuestas.BOTONES_FILTRO_TIENDAS)


async def boton_familia(update: Update, context: Contexto) -> None:
    """Botón `fam|<familia>` de /dispositivo."""
    consulta = update.callback_query
    await consulta.answer()
    texto = await _calcular(respuestas.dispositivo, _almacen(context), consulta.data.split("|", 1)[1])
    await enviar_texto(update.effective_chat, texto)


async def boton_caducado(update: Update, context: Contexto) -> None:
    """Cualquier otro botón (de una versión anterior del bot): aviso breve, sin error."""
    await update.callback_query.answer("Este botón ya no es válido. Escribe /ayuda.")


# =========================================================== tareas programadas (CA1.4, CA3.1)
async def tarea_recogida(context: Contexto) -> None:
    """Percepción + decisión en un hilo; después, acción: avisa al momento de las alertas."""
    almacen, config = context.bot_data["almacen"], context.bot_data["config"]
    try:
        from . import recogida
        informe = await asyncio.to_thread(recogida.ejecutar_recogida, almacen, None, config)
    except Exception:                   # el bot no se cae: lo intenta en el próximo ciclo
        log.exception("La recogida ha fallado. Lo intento otra vez en %d min.", config.intervalo_recogida_min)
        return
    if informe.alertas:                 # `ejecutar_recogida` ya registra su informe en el log
        chats = await enviar_alertas(context.bot, almacen, config, informe.alertas)
        log.info("Aviso de %d alerta(s) enviado a %d chat(s).", len(informe.alertas), chats)


async def enviar_alertas(bot: Any, almacen: Almacen, config: Config, ids: Iterable[int]) -> int:
    """Envía a los chats autorizados un aviso por alerta (color con su texto, título y enlace)."""
    filas = [f for f in (almacen.elemento(i) for i in ids) if f is not None]
    if not filas:
        return 0
    return await difundir(bot, config, respuestas.alertas(filas))


async def tarea_resumen(context: Contexto) -> None:
    """Resumen diario (CA3.1). Si no hay novedades y RESUMEN_SIN_CAMBIOS=no, no envía nada (CA3.2)."""
    almacen, config = context.bot_data["almacen"], context.bot_data["config"]
    try:
        from . import resumen
        texto = await asyncio.to_thread(resumen.resumen_diario, almacen, config, marcar=True)
    except Exception:
        log.exception("No pude preparar el resumen diario.")
        return
    if texto is None:
        log.info("Resumen diario: sin novedades y RESUMEN_SIN_CAMBIOS=no. No envío nada (CA3.2).")
        return
    log.info("Resumen diario enviado a %d chat(s).", await difundir(context.bot, config, texto))


def programar_tareas(job_queue: JobQueue, config: Config) -> None:
    """Ciclo autónomo del robot (Tema 4: polling periódico y programación de tareas).

    - CA1.4: recogida cada `intervalo_recogida_min` minutos; la primera, a los 10 s.
    - CA3.1: resumen diario a `hora_resumen` en la zona horaria de `.env`.
    `misfire_grace_time=None`: si el portátil estaba dormido a la hora, la tarea se ejecuta al despertar.
    """
    opciones = {"misfire_grace_time": None, "coalesce": True}
    job_queue.run_repeating(
        tarea_recogida, interval=config.intervalo_recogida_min * 60, first=PRIMERA_RECOGIDA_S,
        name="recogida", job_kwargs=opciones,
    )
    horas, minutos = config.hora_resumen_tupla
    job_queue.run_daily(
        tarea_resumen, time=Hora(horas, minutos, tzinfo=ZoneInfo(config.zona_horaria)),
        name="resumen_diario", job_kwargs=opciones,
    )


# ======================================================================= errores
async def al_fallar(update: object, context: Contexto) -> None:
    """Registra cualquier error de un handler o tarea. El bot sigue en marcha."""
    error = context.error
    if isinstance(error, NetworkError):
        log.warning("Problema de red con Telegram: %s", error)
        return
    log.error("Error al atender una orden: %s", error, exc_info=error)
    config: Config | None = context.bot_data.get("config")
    chat = update.effective_chat if isinstance(update, Update) else None
    if chat is not None and config is not None and chat.id in config.chats_autorizados:
        try:
            await chat.send_message("⚠️ No he podido completar la orden. Prueba otra vez o escribe /ayuda.")
        except TelegramError:
            pass


def precargar_modulos() -> list[str]:
    """Importa los módulos que cargan librerías pesadas (pandas, matplotlib, qrcode).

    Se llama al arrancar: así el primer /cmp o /cita no paga la importación (CA4.1).
    Si un módulo falla, lo registra; el resto de comandos sigue funcionando.
    """
    cargados = []
    for nombre in MODULOS_PRECARGA:
        try:
            importlib.import_module(f".{nombre}", __package__)
            cargados.append(nombre)
        except Exception:
            log.exception("No pude cargar copiloto.%s: los comandos que lo usan fallarán.", nombre)
    return cargados


async def al_arrancar(app: Application) -> None:
    """Tras conectar: precarga los módulos y registra el menú de comandos (mismos textos que /ayuda)."""
    log.info("Conectado a Telegram como @%s.", app.bot.username)
    await asyncio.to_thread(precargar_modulos)
    try:
        await app.bot.set_my_commands([BotCommand(c, d) for c, _, d in respuestas.COMANDOS])
    except TelegramError as exc:
        log.warning("No pude registrar el menú de comandos: %s", exc)


# ================================================================ construcción
def registrar_handlers(app: Application, filtro: FiltroChatsAutorizados) -> None:
    """Todos los handlers llevan `filtro` (CA7.2). Dentro de un grupo, gana el primero que coincide."""
    comandos = {
        "start": cmd_ayuda, "ayuda": cmd_ayuda, "resumen": cmd_resumen, "seguridad": cmd_seguridad,
        "dispositivo": cmd_dispositivo, "tienda": cmd_tienda,
        "cita": cmd_cita, "ac": cmd_ac, "cmp": cmd_cmp,
    }
    botones = (
        (r"^ac(\|.*)?$", boton_applecare),
        (r"^acpq\|\d+$", boton_porque_ac),
        (r"^cita$", boton_cita),
        (r"^cita\|.+$", boton_cita_tienda),
        (r"^ses\|.+$", boton_sesiones),
        (r"^cmp(\|.*)?$", boton_comparar),
        (r"^tiendas\|(madrid|espana)$", boton_filtro_tiendas),
        (r"^fam\|.+$", boton_familia),
    )
    app.add_handler(Guardian(filtro), group=-1)
    for nombre, funcion in comandos.items():
        app.add_handler(CommandHandler(nombre, funcion, filters=filtro))
    for patron, funcion in botones:
        app.add_handler(BotonHandler(funcion, patron, filtro))
    app.add_handler(BotonHandler(boton_caducado, None, filtro))
    app.add_handler(MessageHandler(filtro & filters.COMMAND, cmd_desconocido))                  # CA4.2
    app.add_handler(MessageHandler(filtro & filters.TEXT & ~filters.COMMAND, cmd_texto_libre))   # CA4.2


def construir_aplicacion(config: Config, almacen: Almacen) -> Application:
    """Crea la aplicación de Telegram: handlers con filtro de seguridad, errores y tareas programadas."""
    if not config.chats_autorizados:
        log.warning(
            "CHATS_AUTORIZADOS está vacío en .env: el bot no responderá a nadie (CA7.2). "
            "Escribe /start al bot en Telegram y ejecuta `make chat-id` para ver tu id."
        )
    defaults = Defaults(
        parse_mode=ParseMode.HTML,
        link_preview_options=LinkPreviewOptions(is_disabled=True),
        tzinfo=ZoneInfo(config.zona_horaria),
    )
    app = Application.builder().token(config.telegram_token).defaults(defaults).post_init(al_arrancar).build()
    app.bot_data["almacen"] = almacen
    app.bot_data["config"] = config
    registrar_handlers(app, FiltroChatsAutorizados(config.chats_autorizados))
    app.add_error_handler(al_fallar)
    if app.job_queue is None:
        raise RuntimeError("Falta la JobQueue: instala python-telegram-bot[job-queue] con make setup.")
    programar_tareas(app.job_queue, config)
    return app
