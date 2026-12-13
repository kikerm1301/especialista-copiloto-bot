# Contratos entre módulos · EspecialistaCopiloto

> **Documento histórico (12 dic 2026).** Es el documento con el que la IA directora coordinó a los 4 agentes que construyeron el robot, escrito sobre `SPEC.md` v1.0. Se conserva sin cambios como prueba del método de trabajo (memoria, apartado 4.3). Algunas partes ya no están vigentes: en la v1.2 se retiraron `/porque`, `/stats` y `/sesiones`, y el zip de la entrega cambió de nombre. **La referencia vigente es `docs/SPEC.md` v1.2.**

> Documento del director (IA) para el equipo de agentes. La especificación funcional es `../SPEC.md` v1.0.
> Si un contrato y `SPEC.md` no coinciden, manda `SPEC.md`: avisa al director.

## Reglas para todos los agentes
1. Escribe **solo** en los archivos que te asigna el director. Si necesitas cambiar otro archivo, dilo en tu informe final.
2. No hagas commits de Git. No toques `.env` ni imprimas su contenido.
3. Ejecuta Python siempre así: `env -u PYTHONPATH .venv/bin/python ...` desde `~/practica2/robot` (el `PYTHONPATH` del sistema trae ROS 2).
4. Los tests no usan internet. Guarda páginas reales en `tests/fixtures/` y úsalas con `tests/falsos.ClienteFalso`. Un test que necesite internet lleva `@pytest.mark.red`.
5. Marca cada test con los criterios que cubre: `@pytest.mark.ca("CA1.1")`. `make check` construye la tabla con esas marcas.
6. Código y comentarios en español. Python 3.12, tipado moderado, funciones puras siempre que se pueda (fáciles de probar y de defender en el examen oral).
7. Textos para Telegram en **HTML** (`parse_mode="HTML"`): escapa los datos externos con `html.escape`. Máximo 4096 caracteres por mensaje.
8. Al terminar, ejecuta `env -u PYTHONPATH .venv/bin/python -m pytest --tabla` y copia la tabla en tu informe.

## Base común (ya existe, del director)
| Módulo | Qué ofrece |
|---|---|
| `copiloto/modelo.py` | `FAMILIAS`, `PRIORIDADES` (código → emoji, nombre, orden), `emoji()`, `nombre_prioridad()`, `orden()` |
| `copiloto/config.py` | `Config` (token, chats autorizados, intervalo, hora del resumen, `resumen_sin_cambios`, zona horaria, ruta de la BD, `dias_novedad_inicial`), `cargar()` |
| `copiloto/fuentes/base.py` | `Elemento` (fuente, id_externo, titulo, url, fecha ISO, detalle, datos: dict, recogido), protocolo `Fuente` (`nombre`, `recoger()`) |
| `copiloto/fuentes/http.py` | `ClienteHTTP` (robots.txt + ≥ 1 s por host): `texto(url)`, `get(url)`, `bytes(url)`, `permitido(url)`; `BloqueadoPorRobots` |
| `copiloto/almacen.py` | `Almacen` SQLite: elementos, tiendas, sesiones, contadores, errores, ejecuciones. Lee el archivo para ver las firmas |
| `tests/conftest.py` | fixtures `almacen` (BD en memoria) y `leer_fixture(nombre)`; tabla de criterios |
| `tests/falsos.py` | `ClienteFalso(paginas)` con la misma API que `ClienteHTTP` |

Códigos de prioridad: `seguridad` 🔴, `tienda` 🏬, `final` 🟠, `beta` 🟡, `noticia` ⚪.
Familias: `iPhone, iPad, Mac, Watch, TV, Vision, AirPods, Home, Otros`.

## 1 · Percepción (agente "percepcion")
Archivos: `copiloto/fuentes/{seguridad,versiones,noticias,tiendas,sesiones}.py`, `tests/fixtures/*`, `tests/test_fuentes.py`.

Cada fuente es una clase con `nombre`, `__init__(self, cliente=None, ...)` (si `cliente` es None crea un `ClienteHTTP`), `recoger() -> list[Elemento]` y una función pura `parsear(texto) -> list[Elemento]` probada con fixtures.

| Clase | `nombre` | URL | Elemento |
|---|---|---|---|
| `FuenteSeguridad` | `seguridad` | https://support.apple.com/en-us/100100 | titulo = nombre de la actualización; url = enlace al aviso (o "" si no hay); fecha = AAAA-MM-DD; detalle = "Disponible para: …"; id_externo estable (url o `titulo|fecha`) |
| `FuenteVersiones` | `versiones` | https://developer.apple.com/news/releases/rss/releases.rss | titulo, url, fecha AAAA-MM-DD, detalle breve, id_externo = guid o enlace |
| `FuenteNoticias` | `noticias` | https://www.apple.com/newsroom/rss-feed.rss | titulo, url, fecha AAAA-MM-DD, detalle breve (sin HTML), id_externo = id o enlace |
| `FuenteTiendas` | `tiendas` | https://www.apple.com/es/retail/storelist/ + página de cada tienda | ver abajo |
| `FuenteSesiones` | `sesiones` | https://www.apple.com/es/today/calendar/<slug>/ | ver abajo |

**Tiendas.** La lista de España está en el JSON `__NEXT_DATA__` de storelist: `props.pageProps.storeList[i]` con `locale == "es_ES"` → `state[]` (provincia) → `store[]` (`id`, `name`, `slug`, `telephone`, `address{city,address1,postalCode,stateName}`). El 12 dic 2026 había **12 tiendas, 5 en Madrid**. Un `Elemento` por tienda: `fuente="tiendas"`, `id_externo=slug`, `titulo=nombre`, `url` de la tienda, y
`datos = {"slug", "nombre", "ciudad", "provincia", "telefono", "direccion", "horario": [...]}`.
El horario es una lista **ordenada y determinista** (para poder comparar entre recogidas):
`[{"dia": "lunes" | "24 dic" | …, "fecha": "AAAA-MM-DD" | None, "horas": "10:00–22:00" | "Cerrado", "especial": bool}]`.
`especial=True` para los días con horario especial (festivos). Lee el horario de la página de la tienda (JSON embebido `__NEXT_DATA__` o `ld+json` `openingHoursSpecification`; elige lo más estable).

**Sesiones.** `FuenteSesiones(cliente=None, slugs: list[str] | None = None)`. Un `Elemento` por sesión: `fuente="sesiones"`, `id_externo=f"{slug}:{id_sesion}"` (estable), `titulo`, `url`, `fecha` = inicio ISO con hora local, `detalle` = descripción breve (≤ 200 caracteres), `datos = {"tienda": slug, "inicio": ISO, "fin": ISO | "", "titulo", "descripcion", "tema"}`. El 11 dic 2026 había 42 sesiones en Parquesur para 14 días. `tema` = categoría que publique Apple (Foto, Música, Arte, Programación…) o "" si no hay.

Una tienda que falla no debe tumbar las demás: registra el fallo con `logging` y sigue; si fallan **todas**, lanza excepción.

## 2 · Decisión (agente "decision")
Archivos: `copiloto/{clasificador,recogida,resumen,trazas,estadisticas}.py`, `scripts/etiquetar.py`, `tests/datos/etiquetado_ingeniero.csv`, `tests/test_decision.py`.

- `clasificador.clasificar(e: Elemento) -> Clasificacion` con `familia: str`, `prioridad: str` (código), `reglas: list[str]` (ids y descripción de las reglas condición–acción aplicadas, p. ej. `"P1: fuente=seguridad → 🔴"`). Reglas explícitas en una lista de datos, no en `if` dispersos.
- `trazas.construir_traza(e, clasificacion) -> dict` (CA6.1: fuente, url, fecha de recogida, reglas, familia, prioridad) y `trazas.explicar(fila: dict) -> str` (CA6.2, HTML para `/porque <id>`).
- `recogida.fuentes_por_defecto(cliente) -> list[Fuente]` y `recogida.ejecutar_recogida(almacen, fuentes=None, config=None) -> InformeRecogida` con `nuevos: list[int]`, `alertas: list[int]` (ids que el bot avisa al momento: 🔴 nuevos y 🏬 cambios de horario), `errores: dict[str, str]`, `por_fuente: dict[str, int]`.
  - Cada fuente en su `try/except`: si falla, `almacen.registrar_error` y sigue (CA1.2).
  - **Línea base:** si `almacen.esta_vacia(fuente)`, los elementos con fecha anterior a `config.dias_novedad_inicial` días se guardan con `notificado=True` y nunca generan alertas (evita cientos de avisos en la primera recogida).
  - `tiendas`: `almacen.guardar_tienda(...)` devuelve el horario anterior; si la tienda ya existía y el horario cambió, crea un `Elemento` de alerta (`fuente="tiendas"`, prioridad `tienda`, título con tienda, día y horario nuevo, CA1b.1) y lo guarda. Las tiendas en sí no van a la tabla `elementos`.
  - `sesiones`: se ejecuta después de tiendas con los slugs de `almacen.tiendas()`; agrupa por tienda y llama a `almacen.reemplazar_sesiones`. No van a `elementos`.
  - Registra la ejecución con `almacen.registrar_ejecucion`.
- `resumen.resumen_diario(almacen, config, marcar=True) -> str | None`: un único mensaje con los pendientes, ordenado por prioridad (CA3.1); sin pendientes → `"✅ Sin cambios desde el último resumen."` si `config.resumen_sin_cambios`, si no `None` (CA3.2). `resumen.resumen_bajo_demanda(almacen) -> str` para `/resumen`: lo recogido en las últimas 24 h, sin marcar nada.
- `estadisticas.grafica_seguridad(almacen, meses=12) -> bytes | None` (PNG, matplotlib backend Agg, CA5.1), `estadisticas.tiempo_medio_ios(almacen) -> float | None` (días, con las fechas de la página de seguridad, CA5.2), `estadisticas.texto_stats(almacen) -> str` (elementos por fuente y prioridad, guías de cita por tienda con `contadores("cita")` CA1c.5, resultados AppleCare+ con `contadores("ac")` CA1d.4, sesiones por tienda y por tema CA1b.5, tiempo medio de iOS).
- **CA2.2:** `tests/datos/etiquetado_ingeniero.csv` con 20 títulos reales y variados (columnas `fuente,titulo,familia,prioridad`), con `familia` y `prioridad` **vacías**: las rellena el ingeniero con `make etiquetar` (`scripts/etiquetar.py`, interactivo: muestra cada título y pide familia y prioridad con números). El test se salta con `pytest.skip("pendiente: el ingeniero debe etiquetar")` mientras haya etiquetas vacías, y exige ≥ 18/20 cuando estén completas.

## 3 · Atención al cliente (agente "atencion")
Archivos: `copiloto/{cita,applecare}.py`, `tests/test_atencion.py`. Sin dependencias de Telegram: funciones puras que devuelven textos, bytes y botones.

- `cita.URL_SOPORTE = "https://getsupport.apple.com/products"`, `cita.TELEFONO = "+34 900 812 703"`.
- `cita.normalizar(texto) -> str` (minúsculas, sin tildes ni espacios extra) y `cita.buscar_tienda(texto, tiendas: list[dict]) -> dict | None` (coincide con slug o nombre; admite parciales como "sol" → Puerta del Sol, "vaguada"; si hay varias coincidencias, None).
- `cita.generar_qr(url) -> bytes` (PNG con `qrcode`).
- `cita.texto_guia(tienda: dict) -> str` (HTML): primero la llamada al **+34 900 812 703** (CA1c.6), después los 6 pasos validados de `SPEC.md` R1c (texto literal) y el horario actual de la tienda (de `tienda["horario"]`). Sin pedir datos del cliente (CA1c.4).
- `cita.texto_tiendas(tiendas, solo_madrid=False) -> str` (lista para CA1c.3 y CA1b.3) y `cita.texto_horario(horario: list[dict]) -> str`.
- `applecare`: flujo **sin estado** codificado en `callback_data` (≤ 64 bytes), p. ej. `ac`, `ac|c=si`, `ac|c=si|d=iphone`, `ac|c=si|d=iphone|s=bateria`. Nada se guarda por cliente (CA1d.4).
  - `applecare.inicio() -> Paso` y `applecare.siguiente(callback_data: str) -> Paso`. `Paso` tiene `texto: str` (HTML), `botones: list[list[tuple[str, str]]]` (etiqueta, callback_data), `qr_png: bytes | None` y `resultado: Resultado | None`.
  - Respuesta "No lo sabe": muestra el QR de `https://checkcoverage.apple.com` y repite la pregunta con Sí / No / "Sigue sin saberlo"; esta última aplica las reglas como "No" y lo dice en el resultado.
  - `applecare.evaluar(cobertura: "si" | "no", dispositivo, sintoma) -> Resultado` con `tipo` (`ssr`, `llamada`, `reserva`, `reclamacion`), `emoji`, `titulo`, `texto`, `regla: int` (1–7), `fuente: str`. Reglas **ordenadas** como datos (tabla de `SPEC.md` R1d, gana la primera que coincide; la 7 es la regla por defecto).
  - Dispositivos: `iphone, ipad, watch, airpods, mac, otro`. Síntomas: `software, perdida, bateria, hardware, dano` (y `otro` → regla 7).
  - 🟢 siempre dice "posible" y las condiciones públicas: sujeto a disponibilidad, cargo por servicio, el dispositivo original pasa a ser de Apple (CA1d.2). Batería: con AppleCare+ **sin coste**; sin AppleCare+ **con coste**.
  - El resultado incluye el botón "❓ ¿Por qué?" con `callback_data = f"acpq|{regla}"`; `applecare.explicar_regla(n) -> str` muestra la condición, el resultado y la fuente pública (CA1d.3). Resultado `reserva` incluye el botón "📅 Guía de cita" con `callback_data="cita"`.

## 4 · Bot y entrega (agente "bot")
Archivos: `copiloto/{bot,respuestas,__main__}.py`, `scripts/empaquetar.py`, `tests/test_bot.py`, `README.md`.

- `respuestas.py`: funciones puras que construyen el texto de cada comando a partir del `Almacen` (fáciles de probar y de cronometrar, CA4.1): `ayuda()`, `seguridad(almacen)`, `dispositivo(almacen, familia)`, `tienda(almacen, texto)`, `sesiones(almacen, texto, dia=None)`, `porque(almacen, arg)`. Usa `cita`, `applecare`, `resumen`, `trazas` y `estadisticas` según sus contratos (los escriben otros agentes en paralelo: programa contra el contrato).
- `bot.construir_aplicacion(config, almacen) -> telegram.ext.Application` (python-telegram-bot 22, asyncio):
  - Filtro de chats autorizados en **todos** los handlers (CA7.2): un chat no autorizado no recibe respuesta; se registra en el log.
  - Comandos de `SPEC.md` R4: `/start` y `/ayuda`, `/resumen`, `/seguridad`, `/dispositivo <familia>`, `/tienda <nombre | madrid | españa>`, `/sesiones <tienda> [día]`, `/cita <tienda>` (envía el QR como foto + guía + botón "🛡️ Orientación AppleCare+" `callback_data="ac"`), `/ac`, `/stats` (texto + gráfica), `/porque <id>`. Comando desconocido o texto libre → ayuda (CA4.2).
  - `CallbackQueryHandler` para `ac…`, `acpq|n`, `cita` (pide la tienda) y los filtros de tiendas. Cuenta con `almacen.incrementar("cita", slug)` y `almacen.incrementar("ac", resultado.tipo)`.
  - `JobQueue`: recogida cada `config.intervalo_recogida_min` minutos (primera a los 10 s; CA1.4) ejecutada con `asyncio.to_thread` para no bloquear los comandos; resumen diario con `run_daily` a `config.hora_resumen` en `config.zona_horaria` (CA3.1). Tras cada recogida, envía al momento las `alertas` del informe.
- `__main__.py`: `python -m copiloto` arranca el bot; `recoger` hace una recogida e imprime el informe; `resumen` imprime el resumen pendiente sin marcar; `chat-id` consulta `getUpdates` y muestra solo el id y el nombre de cada chat (para rellenar `CHATS_AUTORIZADOS`), sin imprimir el token.
- `scripts/empaquetar.py` (`make zip`, CA8.2/CA7.1): crea `entrega/practica2-BT0085.zip` con los archivos de `git ls-files` + `../memoria/memoria-academica.pdf` si existe (si no, aviso). Comprueba que no entra `.env`, nada de `datos/` ni `.venv/`, y que el valor del token de `.env` no aparece en ningún archivo empaquetado. Si algo falla, borra el zip y sale con error.
