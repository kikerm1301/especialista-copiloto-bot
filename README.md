# EspecialistaCopiloto

Bot de Telegram que ayuda al especialista técnico de una tienda de productos Apple. Vigila 5 fuentes públicas de Apple, avisa de lo urgente y responde a consultas desde el móvil, delante del cliente.

> Proyecto académico: Práctica 2 de Robótica (ETSISI-UPM, curso 2026–2027). Autor: Enrique Revueltas Magdalena.
> No es un producto oficial de Apple ni tiene relación con Apple Inc. Solo usa información pública.

## Qué hace

- **Vigila 5 fuentes públicas** cada 60 minutos: avisos de seguridad, versiones de software, noticias oficiales, las 12 tiendas Apple de España y sus sesiones de *Today at Apple*.
- **Avisa al momento** de las actualizaciones de seguridad y de los cambios de horario de una tienda (por ejemplo, un festivo).
- **Envía un resumen diario** a las 09:00, ordenado por prioridad.
- **Ayuda en la atención al cliente:** guía de cita con un código QR, orientación sobre AppleCare+ y comparación de modelos.

Cada aviso lleva un color con su significado:

| Color | Significado |
|---|---|
| 🔴 Seguridad | Corrige fallos de seguridad: recomienda actualizar |
| 🏬 Tiendas | Cambio de horario en una tienda |
| 🟠 Versión final | Versión nueva disponible para los clientes |
| 🟡 Beta / RC | Versión de prueba para desarrolladores, no para clientes |
| ⚪ Noticia | Información general |

## Comandos de Telegram

| Comando | Qué hace | Ejemplo |
|---|---|---|
| `/resumen` | Novedades de las últimas 24 horas | `/resumen` |
| `/seguridad` | Últimas actualizaciones de seguridad | `/seguridad` |
| `/dispositivo <familia>` | Novedades de una familia: iPhone, iPad, Mac, Watch, TV, Vision, AirPods, Home | `/dispositivo iPhone` |
| `/tienda <nombre> [día]` | Horario y sesiones de *Today at Apple* de una tienda. También acepta `madrid` o `españa` | `/tienda Puerta del Sol mañana` |
| `/cita <tienda>` | Guía para que el cliente pida cita: teléfono de soporte, código QR y pasos | `/cita Parquesur` |
| `/ac` | Orientación AppleCare+ con botones: cobertura → dispositivo → síntoma. El botón «❓ ¿Por qué?» explica la regla aplicada | `/ac` |
| `/cmp` | Compara dos modelos en la web oficial de Apple | `/cmp` |
| `/ayuda` | Lista de comandos | `/ayuda` |

El día de `/tienda` puede ser `hoy`, `mañana`, `2026-12-20` o `20/12`. Si escribes un comando desconocido, el bot muestra la ayuda.

## Usar el bot en Telegram

El bot es **@Superinforbot**. Para usarlo:

1. En Telegram, busca **@Superinforbot** y pulsa **Iniciar** (o escribe `/start`).
2. Pide al administrador del bot que autorice tu chat. Mientras tu chat no esté autorizado, el bot no responde (por seguridad, CA7.2).
3. Cuando el administrador te confirme el acceso, escribe `/ayuda` para ver los comandos.

El bot solo responde mientras está en marcha en el equipo del administrador.

## Poner en marcha el bot (administrador)

Esta sección es para el administrador de @Superinforbot: la persona que tiene su token.

**Requisitos:** Linux (probado en Ubuntu 24.04), Python 3.12, `make` y conexión a internet.

### 1. Descarga el proyecto e instala las dependencias

```bash
git clone <url-del-repositorio> especialista-copiloto
cd especialista-copiloto
make setup
```

`make setup` crea el entorno virtual `.venv` e instala las versiones exactas de `requirements.txt`.

### 2. Obtén el token de @Superinforbot

El token es la contraseña del bot: quien lo tiene controla el bot. Por eso **no está en el repositorio ni en la entrega**, y nunca se debe publicar.

1. En Telegram, abre una conversación con **@BotFather** desde la cuenta que creó el bot.
2. Escribe `/mybots`, elige **@Superinforbot** y pulsa **API Token**.
3. Copia el token.

### 3. Configura el robot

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

### 4. Autoriza los chats

El bot solo responde a los chats de `CHATS_AUTORIZADOS`. Para autorizar a una persona (también a ti):

1. La persona escribe cualquier mensaje a @Superinforbot.
2. Con el bot parado, ejecuta `make chat-id`. El comando muestra el id de los chats que escribieron al bot. Si el bot está en marcha, su registro muestra el id de cada chat no autorizado que le escribe.
3. Añade el id en `CHATS_AUTORIZADOS` dentro de `.env`, separado por comas.
4. Reinicia el bot para que lea el cambio.

### 5. Arranca el bot

```bash
make run
```

El bot hace la primera recogida unos segundos después de arrancar. Mantén la terminal abierta: el bot funciona mientras el proceso esté en marcha. Para pararlo, pulsa `Ctrl+C`.

### Alternativa: usar el robot con otro bot

Si no tienes el token de @Superinforbot, puedes usar el mismo código con un bot propio. En el paso 2, escribe `/newbot` a @BotFather en lugar de `/mybots`, y usa el token del bot nuevo.

## Seguridad y privacidad

- El token solo está en `.env`. Git ignora `.env` y nunca entra en el zip de la entrega.
- El bot solo responde a los chats de `CHATS_AUTORIZADOS`.
- El bot no pide ni guarda datos de clientes. No reserva citas: el cliente reserva en su propio móvil. De AppleCare+ solo guarda contadores anónimos por tipo de resultado.
- El robot respeta `robots.txt` y espera al menos 1 segundo entre peticiones a la misma web.

## Comandos de terminal: administrar y verificar el robot

Estos comandos los usa quien instala y mantiene el robot, en la terminal del equipo donde está instalado. No son comandos de Telegram. `make ayuda` muestra la lista completa.

### Administrar el bot

| Comando | Qué hace |
|---|---|
| `make run` | Arranca el bot |
| `make chat-id` | Muestra el id de los chats que escribieron al bot, para `CHATS_AUTORIZADOS` |
| `make recoger` | Una recogida manual de las 5 fuentes, sin Telegram |
| `make resumen` | Muestra el resumen pendiente en la terminal |
| `make estadisticas` | Análisis de datos y gráfica PNG en `datos/` |

### Verificar el robot (desarrollo y evaluación)

Estos comandos comprueban la calidad del robot. **No lo entrenan:** el clasificador usa tablas de reglas fijas, escritas a mano, y no aprende de los datos.

| Comando | Qué hace |
|---|---|
| `make check` | Comprueba que el robot cumple la especificación: ejecuta los tests sin internet y muestra la tabla criterio → resultado. Úsalo en una instalación nueva y después de cada cambio en el código o en las dependencias. Si no cambia nada, el resultado es siempre el mismo: así se ve que un cambio ha roto algo |
| `make check-red` | Como `make check`, e incluye 6 tests que leen las webs reales de Apple. Detecta si Apple ha cambiado una página y una fuente ha dejado de funcionar |
| `make etiquetar` | Mide el clasificador: una persona etiqueta a mano 20 títulos reales sin ver la respuesta del robot, y `make check` cuenta los aciertos (criterio CA2.2: 18 o más). Los 20 títulos ya están etiquetados |
| `make zip` | Genera el zip de la entrega académica y lo prueba descomprimido |

## Estructura del proyecto

| Ruta | Contenido |
|---|---|
| `copiloto/fuentes/` | Percepción: una clase por fuente (scraping estático, RSS y JSON embebido) |
| `copiloto/clasificador.py`, `copiloto/applecare.py` | Decisión: tablas de reglas condición–acción |
| `copiloto/bot.py`, `copiloto/respuestas.py` | Acción: bot de Telegram y textos de cada comando |
| `copiloto/almacen.py` | Almacén SQLite (`datos/copiloto.db`, se crea al arrancar) |
| `tests/` | Tests sin internet, con páginas reales de Apple guardadas en `tests/fixtures/` |
| `scripts/` | Etiquetado manual (`etiquetar.py`) y empaquetado de la entrega (`empaquetar.py`) |
| `docs/CONTRATOS.md` | Documento histórico (v1.0) con el que se coordinó a los agentes de IA |

La especificación con los requisitos y los criterios de aceptación (`SPEC.md`, v1.2) va en `docs/SPEC.md` dentro del zip de la entrega. En el zip, el código está en la carpeta `Codigo-Fuente/` y la memoria en PDF, junto a ella. Cita fichas de decisión (ADR-0xx) del proceso de desarrollo, que no forman parte del repositorio.

## Limitaciones conocidas

- Cada elemento tiene una sola familia. Los avisos conjuntos «iOS and iPadOS» cuentan solo en una familia en `/dispositivo` y en la gráfica.
- Las tiendas y las sesiones son solo de España.
- El robot lee las webs públicas de Apple. Si Apple cambia la estructura de una página, la fuente correspondiente deja de recoger datos hasta que se adapte. Las demás fuentes siguen funcionando.
- El bot funciona en local: necesita un equipo encendido con el proceso en marcha.
