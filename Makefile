# Comandos del proyecto EspecialistaCopiloto. Escribe `make ayuda` para ver la lista.
# PYTHONPATH vacío: evita que los paquetes de ROS 2 del sistema entren en el entorno.
PY = env -u PYTHONPATH .venv/bin/python

ayuda:      ## Muestra esta lista
	@grep -E '^[a-z-]+:.*## ' Makefile | sed -E 's/:[^#]*## / → /'

setup:      ## Crea el entorno virtual e instala las dependencias
	python3 -m venv .venv && env -u PYTHONPATH .venv/bin/pip install -r requirements.txt

test:       ## Ejecuta los tests rápidos (sin internet)
	$(PY) -m pytest

check:      ## Tests + tabla criterio → resultado (CA8.1)
	$(PY) -m pytest --tabla

check-red:  ## Como check, e incluye los tests que usan internet
	$(PY) -m pytest --tabla --red

robots:     ## Demo de CA1.3: qué URL de apple.com permite robots.txt y qué regla decide
	$(PY) scripts/demo_robots.py

run:        ## Arranca el bot de Telegram
	$(PY) -m copiloto

recoger:    ## Ejecuta una recogida manual, sin Telegram
	$(PY) -m copiloto recoger

resumen:    ## Muestra el resumen pendiente, sin marcarlo como enviado
	$(PY) -m copiloto resumen

estadisticas: ## Análisis de datos (R5): estadísticas y gráfica PNG en datos/
	$(PY) -m copiloto estadisticas

chat-id:    ## Muestra el ID de los chats que escribieron al bot (para CHATS_AUTORIZADOS)
	$(PY) -m copiloto chat-id

etiquetar:  ## El ingeniero etiqueta los 20 elementos de CA2.2
	$(PY) scripts/etiquetar.py

zip:        ## Genera el .zip de entrega (código + memoria PDF de 3 a 5 págs., sin .env ni datos) y lo prueba descomprimido (CA8.2)
	$(PY) scripts/empaquetar.py

.PHONY: ayuda setup test check check-red run recoger resumen estadisticas chat-id etiquetar zip
