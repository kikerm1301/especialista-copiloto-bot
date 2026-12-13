"""Cliente HTTP educado (CA1.3): respeta `robots.txt` y espera entre peticiones.

Todas las fuentes comparten un único `ClienteHTTP`, así la espera mínima por web
se cumple aunque varias fuentes pidan páginas del mismo dominio.
"""
from __future__ import annotations

import logging
import threading
import time
from typing import Callable
from urllib import robotparser
from urllib.parse import urlsplit

import requests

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
        self._robots: dict[str, robotparser.RobotFileParser] = {}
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
    def _parser_robots(self, url: str) -> robotparser.RobotFileParser:
        partes = urlsplit(url)
        base = f"{partes.scheme}://{partes.netloc}"
        if base not in self._robots:
            rp = robotparser.RobotFileParser()
            try:
                r = self._descargar(base + "/robots.txt")
                if r.status_code in (401, 403):
                    rp.disallow_all = True
                elif r.status_code >= 400:
                    rp.allow_all = True
                else:
                    rp.parse(r.text.splitlines())
            except requests.RequestException as exc:   # sin robots.txt accesible: no arriesgamos
                log.warning("No se pudo leer %s/robots.txt: %s", base, exc)
                rp.disallow_all = True
            self._robots[base] = rp
        return self._robots[base]

    def permitido(self, url: str) -> bool:
        return self._parser_robots(url).can_fetch(self.user_agent, url)

    # --- API pública ---------------------------------------------------------
    def get(self, url: str) -> requests.Response:
        """Descarga `url` si `robots.txt` lo permite. Lanza excepción si falla."""
        if not self.permitido(url):
            raise BloqueadoPorRobots(f"robots.txt prohíbe {url}")
        r = self._descargar(url)
        r.raise_for_status()
        return r

    def texto(self, url: str) -> str:
        r = self.get(url)
        r.encoding = r.encoding or "utf-8"
        return r.text

    def bytes(self, url: str) -> bytes:
        return self.get(url).content
