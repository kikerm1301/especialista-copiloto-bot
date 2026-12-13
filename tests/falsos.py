"""Dobles de prueba compartidos: permiten probar las fuentes sin internet."""
from __future__ import annotations

from dataclasses import dataclass

import requests


@dataclass
class RespuestaFalsa:
    url: str
    text: str
    status_code: int = 200
    encoding: str = "utf-8"

    @property
    def content(self) -> bytes:
        return self.text.encode(self.encoding)

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code} para {self.url}")


class ClienteFalso:
    """Imita `ClienteHTTP`: sirve páginas guardadas en lugar de descargarlas.

    `paginas` asocia una URL con su texto, o con una excepción para simular un fallo.
    Una URL que no está en `paginas` responde 404.
    """

    def __init__(self, paginas: dict[str, str | Exception]) -> None:
        self.paginas = paginas
        self.pedidas: list[str] = []

    def permitido(self, url: str) -> bool:
        return True

    def get(self, url: str) -> RespuestaFalsa:
        self.pedidas.append(url)
        valor = self.paginas.get(url)
        if isinstance(valor, Exception):
            raise valor
        if valor is None:
            r = RespuestaFalsa(url, "", 404)
        else:
            r = RespuestaFalsa(url, valor)
        r.raise_for_status()
        return r

    def texto(self, url: str) -> str:
        return self.get(url).text

    def bytes(self, url: str) -> bytes:
        return self.get(url).content
