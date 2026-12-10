# Comandos estándar del proyecto
PY=.venv/bin/python

setup:  ## Crea el entorno e instala dependencias
	python3 -m venv .venv && .venv/bin/pip install -r requirements.txt

test:   ## Ejecuta los tests
	$(PY) -m pytest -q

check:  ## Tests + tabla de criterios de aceptación
	$(PY) -m pytest -q -rA | tee datos/ultimo-check.txt

run:    ## Arranca el robot
	$(PY) -m copiloto

zip:    ## Genera el .zip de entrega (sin .env ni datos)
	mkdir -p entrega && git archive --format=zip -o entrega/practica2-BT0085.zip HEAD

.PHONY: setup test check run zip
