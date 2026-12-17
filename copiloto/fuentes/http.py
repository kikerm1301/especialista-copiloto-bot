"""Cliente HTTP educado (CA1.3): respeta `robots.txt` y espera entre peticiones.

Todas las fuentes comparten un único `ClienteHTTP`, así la espera mínima por web
se cumple aunque varias fuentes pidan páginas del mismo dominio.
"""
from __future__ import annotations

import logging
import threading
import time
from typing import Callable
from urllib.parse import urlsplit

import requests

from copiloto.fuentes.robots import Decision, ReglasRobots

log = logging.getLogger(__name__)

USER_AGENT = "EspecialistaCopiloto/1.0 (robot academico; Python requests)"


class BloqueadoPorRobots(PermissionError):
    """La URL está prohibida por el `robots.txt` de la web."""


class ClienteHTTP:
    def __init__(
        self,
        espera_min: float = 1.0,
        timeout: float = 20.0,
        user_agent: str = USER_AGENT,
        sesion: requests.Session | None = None,
        reloj: Callable[[], float] = time.monotonic,
        dormir: Callable[[float], None] = time.sleep,
    ) -> None:
        self.espera_min = espera_min
        self.timeout = timeout
        self.user_agent = user_agent
        self.sesion = sesion or requests.Session()
        self.sesion.headers.update({"User-Agent": user_agent, "Accept-Language": "es-ES,es;q=0.9,en;q=0.8"})
        self._reloj = reloj
        self._dormir = dormir
        self._ultima: dict[str, float] = {}           # host -> instante de la última petición
        self._robots: dict[str, ReglasRobots] = {}   # web -> reglas de su robots.txt
        self._cerrojo = threading.Lock()

    # --- espera entre peticiones al mismo host -------------------------------
    def _esperar_turno(self, host: str) -> None:
        with self._cerrojo:
            ultima = self._ultima.get(host)
            if ultima is not None:
                falta = self.espera_min - (self._reloj() - ultima)
                if falta > 0:
                    self._dormir(falta)
            self._ultima[host] = self._reloj()

    def _descargar(self, url: str) -> requests.Response:
        host = urlsplit(url).netloc
        self._esperar_turno(host)
        log.debug("GET %s", url)
        return self.sesion.get(url, timeout=self.timeout)

    # --- robots.txt ----------------------------------------------------------
    def reglas(self, url: str) -> ReglasRobots:
        """Reglas del `robots.txt` de la web de `url`. Lo descarga una sola vez por web."""
        partes = urlsplit(url)
        base = f"{partes.scheme}://{partes.netloc}"
        if base not in self._robots:
            try:
                r = self._descargar(base + "/robots.txt")
                if r.status_code in (401, 403):
                    reglas = ReglasRobots.todo(False, f"robots.txt responde {r.status_code}: todo prohibido")
                elif r.status_code >= 400:
                    reglas = ReglasRobots.todo(True, f"robots.txt responde {r.status_code}: todo permitido")
                else:
                    reglas = ReglasRobots.desde_texto(r.text)
            except requests.RequestException as exc:   # sin robots.txt accesible: no arriesgamos
                log.warning("No se pudo leer %s/robots.txt: %s", base, exc)
                reglas = ReglasRobots.todo(False, "robots.txt inaccesible: todo prohibido")
            self._robots[base] = reglas
        return self._robots[base]

    def decision(self, url: str) -> Decision:
        """Si `robots.txt` permite `url` y qué regla lo decide."""
        return self.reglas(url).decidir(self.user_agent, url)

    def permitido(self, url: str) -> bool:
        return self.decision(url).permitida

    # --- API pública ---------------------------------------------------------
    def get(self, url: str) -> requests.Response:
        """Descarga `url` si `robots.txt` lo permite. Lanza excepción si falla."""
        decision = self.decision(url)
        if not decision.permitida:
            raise BloqueadoPorRobots(f"robots.txt prohíbe {url} ({decision.motivo})")
        r = self._descargar(url)
        r.raise_for_status()
        return r

    def texto(self, url: str) -> str:
        r = self.get(url)
        r.encoding = r.encoding or "utf-8"
        return r.text

    def bytes(self, url: str) -> bytes:
        return self.get(url).content
