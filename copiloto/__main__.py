"""Punto de entrada del robot: `python -m copiloto [orden]`.

Sin orden arranca el bot de Telegram (`make run`). Órdenes:
- `recoger`: hace una recogida ahora, sin Telegram, e imprime el informe (`make recoger`).
- `resumen`: imprime el resumen pendiente sin marcarlo como enviado (`make resumen`).
- `chat-id`: muestra los chats que escribieron al bot, para rellenar `CHATS_AUTORIZADOS` (`make chat-id`).

El token de Telegram nunca se imprime (CA7.1): el formato del log lo tapa si aparece.
"""
from __future__ import annotations

import logging
import sys
from pathlib import Path
from typing import Any

from .config import Config, cargar
from .modelo import emoji

log = logging.getLogger("copiloto")

USO = """Uso: python -m copiloto [orden]

  (sin orden)  arranca el bot de Telegram                        (make run)
  recoger      hace una recogida ahora e imprime el informe      (make recoger)
  resumen      muestra el resumen pendiente, sin marcarlo        (make resumen)
  estadisticas análisis de datos y gráfica PNG en datos/        (make estadisticas)
  chat-id      muestra el id de los chats que escribieron al bot (make chat-id)"""

API_TELEGRAM = "https://api.telegram.org"
TOKEN_EJEMPLO = "pon-aqui-el-token"             # valor de .env.ejemplo
NIVELES_ES = {logging.DEBUG: "DEPURACIÓN", logging.WARNING: "AVISO", logging.CRITICAL: "CRÍTICO"}
FALTA_TOKEN = "Falta TELEGRAM_TOKEN en .env. Copia .env.ejemplo a .env y pega el token de @BotFather."


# ======================================================================= log
class FormatoSinToken(logging.Formatter):
    """Formato del log que tapa el token si aparece en un mensaje o en una traza (CA7.1)."""

    def __init__(self, token: str = "") -> None:
        super().__init__("%(asctime)s %(levelname)-8s %(name)s · %(message)s", datefmt="%H:%M:%S")
        self.token = token

    def format(self, record: logging.LogRecord) -> str:
        texto = super().format(record)
        return texto.replace(self.token, "<TOKEN>") if self.token else texto


def configurar_log(token: str = "", nivel: int = logging.INFO) -> None:
    """Log a la consola, en español, sin el token."""
    for numero, nombre in NIVELES_ES.items():
        logging.addLevelName(numero, nombre)
    consola = logging.StreamHandler()
    consola.setFormatter(FormatoSinToken(token))
    logging.basicConfig(level=nivel, handlers=[consola], force=True)
    # httpx registra cada petición con la URL completa, que lleva el token: solo avisos y errores.
    for ruidoso in ("httpx", "httpcore", "urllib3", "apscheduler", "telegram"):
        logging.getLogger(ruidoso).setLevel(logging.WARNING)


def token_valido(token: str) -> bool:
    return bool(token) and token != TOKEN_EJEMPLO and ":" in token


def ocultar(texto: str, token: str) -> str:
    """Quita el token de un texto (p. ej., el mensaje de una excepción de `requests`, que lleva la URL)."""
    return texto.replace(token, "<TOKEN>") if token else texto


# ==================================================================== órdenes
def arrancar_bot(config: Config) -> int:
    """`make run`: el robot autónomo (recogida periódica + resumen diario + comandos)."""
    if not token_valido(config.telegram_token):
        log.error(FALTA_TOKEN)
        return 1
    from telegram.error import InvalidToken, TelegramError

    from .almacen import Almacen
    from .bot import PRIMERA_RECOGIDA_S, construir_aplicacion

    almacen = Almacen(config.ruta_bd)
    try:
        app = construir_aplicacion(config, almacen)
        log.info(
            "EspecialistaCopiloto en marcha: recogida cada %d min (la primera en %d s), resumen diario "
            "a las %s (%s), %d chat(s) autorizado(s). Para pararlo: Ctrl+C.",
            config.intervalo_recogida_min, PRIMERA_RECOGIDA_S, config.hora_resumen, config.zona_horaria,
            len(config.chats_autorizados),
        )
        app.run_polling()
    except InvalidToken:
        log.error("Telegram rechaza el token. Revisa TELEGRAM_TOKEN en .env.")
        return 1
    except TelegramError as exc:
        log.error("No puedo conectar con Telegram (%s). Revisa la conexión a internet.", exc)
        return 1
    finally:
        almacen.cerrar()
    log.info("Bot parado.")
    return 0


def texto_informe(informe: Any, almacen: Any) -> str:
    """Informe de una recogida para la consola (`make recoger`)."""
    lineas = ["Recogida terminada.", "", "Elementos por fuente:"]
    for fuente, n in sorted(informe.por_fuente.items()):
        lineas.append(f"  {fuente:<12} {n:>5}")
    historicos = getattr(informe, "historicos", 0)
    base = f" ({historicos} históricos de la línea base, sin aviso)" if historicos else ""
    lineas += ["", f"Elementos nuevos: {len(informe.nuevos)}{base} · alertas: {len(informe.alertas)}"]
    for id_ in informe.alertas:
        fila = almacen.elemento(id_)
        if fila is not None:
            lineas.append(f"  {emoji(fila['prioridad'])} [{id_}] {fila['titulo']}")
    if informe.errores:
        lineas += ["", "Fuentes con error (las demás se procesaron, CA1.2):"]
        lineas += [f"  {fuente}: {mensaje}" for fuente, mensaje in informe.errores.items()]
    return "\n".join(lineas)


def recoger(config: Config) -> int:
    """`make recoger`: una recogida manual, sin Telegram."""
    from . import recogida
    from .almacen import Almacen

    almacen = Almacen(config.ruta_bd)
    try:
        informe = recogida.ejecutar_recogida(almacen, None, config)
        print(texto_informe(informe, almacen))
    finally:
        almacen.cerrar()
    return 0


def resumen(config: Config) -> int:
    """`make resumen`: el resumen pendiente en texto plano, sin marcar nada como enviado."""
    from . import resumen as modulo_resumen
    from .almacen import Almacen
    from .respuestas import html_a_texto

    almacen = Almacen(config.ruta_bd)
    try:
        texto = modulo_resumen.resumen_diario(almacen, config, marcar=False)
    finally:
        almacen.cerrar()
    if texto is None:
        print("Sin cambios pendientes. Con RESUMEN_SIN_CAMBIOS=no, el bot no enviaría nada (CA3.2).")
    else:
        print(html_a_texto(texto, con_enlaces=True))
    return 0


def chats_de_updates(updates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Chats distintos de una respuesta de `getUpdates`: solo id, tipo y nombre."""
    vistos: dict[int, dict[str, Any]] = {}
    for update in updates:
        for valor in update.values():
            if not isinstance(valor, dict):
                continue
            chat = valor.get("chat") or (valor.get("message") or {}).get("chat")
            if not isinstance(chat, dict) or "id" not in chat or chat["id"] in vistos:
                continue
            nombre = (
                chat.get("title")
                or " ".join(x for x in (chat.get("first_name"), chat.get("last_name")) if x)
                or (f"@{chat['username']}" if chat.get("username") else "")
            )
            vistos[chat["id"]] = {"id": chat["id"], "tipo": chat.get("type", "?"), "nombre": nombre}
    return list(vistos.values())


def chat_id(config: Config) -> int:
    """`make chat-id`: muestra el id de los chats que escribieron al bot (para CHATS_AUTORIZADOS)."""
    token = config.telegram_token
    if not token_valido(token):
        print(FALTA_TOKEN, file=sys.stderr)
        return 1
    import requests

    try:
        respuesta = requests.get(f"{API_TELEGRAM}/bot{token}/getUpdates", timeout=20)
        datos = respuesta.json()
    except (requests.RequestException, ValueError) as exc:     # el mensaje puede llevar la URL: se tapa el token
        print(f"No pude consultar a Telegram: {ocultar(str(exc), token)}", file=sys.stderr)
        return 1
    if not datos.get("ok"):
        consejo = ("Revisa TELEGRAM_TOKEN en .env." if datos.get("error_code") == 401
                   else "Si el bot está en marcha (make run), páralo antes con Ctrl+C.")
        print(f"Telegram respondió con un error: {ocultar(str(datos.get('description', '')), token)}\n{consejo}",
              file=sys.stderr)
        return 1
    chats = chats_de_updates(datos.get("result", []))
    if not chats:
        print("No hay mensajes recientes. Escribe /start al bot en Telegram y repite: make chat-id")
        return 0
    print("Chats que han escrito al bot:")
    for chat in chats:
        print(f"  {chat['id']:>15}  {chat['tipo']:<11} {chat['nombre']}")
    print("\nCopia el id en CHATS_AUTORIZADOS de .env (varios, separados por comas) y arranca con: make run")
    return 0


def estadisticas(config: Config) -> int:
    """`make estadisticas`: análisis de datos (R5) en la terminal y gráfica PNG en datos/.

    El comando /stats de Telegram se retiró el 13 dic 2026 (decisión del ingeniero); el
    análisis se mantiene aquí porque el enunciado pide análisis de datos.
    """
    from . import estadisticas as modulo
    from .almacen import Almacen
    from .respuestas import html_a_texto

    almacen = Almacen(config.ruta_bd)
    try:
        print(html_a_texto(modulo.texto_stats(almacen)))
        png = modulo.grafica_seguridad(almacen)
    finally:
        almacen.cerrar()
    if png:
        ruta = Path(config.ruta_bd).parent / "grafica-seguridad.png"
        ruta.write_bytes(png)
        print(f"\n📊 Gráfica guardada en {ruta}")
    else:
        print("\n📊 Sin datos de seguridad todavía: ejecuta make recoger.")
    return 0

# ======================================================================= main
def main(argv: list[str] | None = None) -> int:
    argumentos = sys.argv[1:] if argv is None else argv
    orden = argumentos[0] if argumentos else ""
    if orden in ("-h", "--help", "--ayuda", "ayuda"):
        print(USO)
        return 0
    ordenes = {"": arrancar_bot, "recoger": recoger, "resumen": resumen, "chat-id": chat_id,
               "estadisticas": estadisticas}
    if orden not in ordenes:
        print(f"Orden desconocida: {orden}\n\n{USO}", file=sys.stderr)
        return 2
    config = cargar()
    configurar_log(config.telegram_token)
    return ordenes[orden](config)


if __name__ == "__main__":
    sys.exit(main())
