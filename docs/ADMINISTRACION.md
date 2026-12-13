# Guía del administrador · EspecialistaCopiloto

Esta guía es para el administrador de **@Superinforbot**: la persona que tiene su token y lo pone en marcha. Para usar el bot desde Telegram, basta con el [README](../README.md).

> Documento del repositorio: no forma parte del zip de la entrega académica.

**Requisitos:** Linux (probado en Ubuntu 24.04), Python 3.12, `make` y conexión a internet.

## 1. Descarga el proyecto e instala las dependencias

```bash
git clone <url-del-repositorio> especialista-copiloto
cd especialista-copiloto
make setup
```

`make setup` crea el entorno virtual `.venv` e instala las versiones exactas de `requirements.txt`.

## 2. Obtén el token de @Superinforbot

El token es la contraseña del bot: quien lo tiene controla el bot. Por eso **no está en el repositorio ni en la entrega**, y nunca se debe publicar.

1. En Telegram, abre una conversación con **@BotFather** desde la cuenta que creó el bot.
2. Escribe `/mybots`, elige **@Superinforbot** y pulsa **API Token**.
3. Copia el token.

## 3. Configura el robot

```bash
cp .env.ejemplo .env
```

Abre `.env` y pega el token en `TELEGRAM_TOKEN`. El resto de valores tiene un valor por defecto:

| Variable | Qué configura | Por defecto |
|---|---|---|
| `TELEGRAM_TOKEN` | Token del bot (obligatorio) | — |
| `CHATS_AUTORIZADOS` | Chats que pueden usar el bot, separados por comas | vacío |
| `INTERVALO_RECOGIDA_MIN` | Minutos entre recogidas | `60` |
| `HORA_RESUMEN` | Hora del resumen diario (HH:MM) | `09:00` |
| `RESUMEN_SIN_CAMBIOS` | `si`: envía «Sin cambios» si no hay novedades; `no`: no envía nada | `si` |
| `ZONA_HORARIA` | Zona horaria | `Europe/Madrid` |

## 4. Autoriza los chats

El bot solo responde a los chats de `CHATS_AUTORIZADOS`. Para autorizar a una persona (también a ti):

1. La persona escribe cualquier mensaje a @Superinforbot.
2. Con el bot parado, ejecuta `make chat-id`. El comando muestra el id de los chats que escribieron al bot. Si el bot está en marcha, su registro muestra el id de cada chat no autorizado que le escribe.
3. Añade el id en `CHATS_AUTORIZADOS` dentro de `.env`, separado por comas.
4. Reinicia el bot para que lea el cambio.

## 5. Arranca el bot

```bash
make run
```

El bot hace la primera recogida unos segundos después de arrancar. Mantén la terminal abierta: el bot funciona mientras el proceso esté en marcha. Para pararlo, pulsa `Ctrl+C`.

## Alternativa: usar el robot con otro bot

Si no tienes el token de @Superinforbot, puedes usar el mismo código con un bot propio. En el paso 2, escribe `/newbot` a @BotFather en lugar de `/mybots`, y usa el token del bot nuevo.
