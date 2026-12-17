"""Reglas de `robots.txt` según la RFC 9309, con los comodines `*` y `$`.

`urllib.robotparser` (biblioteca estándar) compara el principio de la ruta letra a
letra y no entiende `*` ni `$`. Con la regla `Disallow: /tmall*` de apple.com dejaba
descargar `/tmall-x`. Este módulo lo sustituye (bitácora, 16 dic 2026).

Cómo decide (RFC 9309, apartado 2.2):
1. Elige el grupo cuyo `User-agent` coincide con el nombre del robot; si no hay, el grupo `*`.
2. Entre las reglas `Allow`/`Disallow` del grupo que coinciden con la ruta, gana la más
   larga (la más específica). Si empatan, gana `Allow`.
3. Si ninguna regla coincide, la URL está permitida. `/robots.txt` siempre está permitida.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import quote, unquote, urlsplit

# Caracteres que no se codifican al normalizar (RFC 3986), más `*` y `$` de los patrones.
_SEGUROS = "/:@!$&'()*+,;=?~-._"


@dataclass(frozen=True)
class Regla:
    permite: bool
    patron: str

    def __str__(self) -> str:
        return f"{'Allow' if self.permite else 'Disallow'}: {self.patron}"

    @property
    def _regex(self) -> re.Pattern[str]:
        patron = _normalizar(self.patron)
        fin = patron.endswith("$")
        if fin:
            patron = patron[:-1]
        cuerpo = ".*".join(re.escape(trozo) for trozo in patron.split("*"))
        return re.compile(cuerpo + (r"\Z" if fin else ""), re.DOTALL)

    def coincide(self, ruta: str) -> bool:
        return self._regex.match(ruta) is not None


@dataclass(frozen=True)
class Decision:
    permitida: bool
    motivo: str                 # texto para el registro y la demo: qué regla decidió
    regla: Regla | None = None  # None: no decidió ninguna regla concreta


@dataclass
class ReglasRobots:
    grupos: dict[str, list[Regla]] = field(default_factory=dict)  # agente (minúsculas) -> reglas
    fijo: Decision | None = None  # si existe, decide todas las URL (p. ej. robots.txt inaccesible)

    # --- construcción ----------------------------------------------------------
    @classmethod
    def desde_texto(cls, texto: str) -> "ReglasRobots":
        grupos: dict[str, list[Regla]] = {}
        agentes: list[str] = []    # agentes del grupo que se está leyendo
        leyendo_agentes = False    # True mientras se encadenan líneas `User-agent`
        for linea in texto.splitlines():
            linea = linea.split("#", 1)[0].strip()
            if ":" not in linea:
                continue
            clave, valor = (parte.strip() for parte in linea.split(":", 1))
            clave = clave.lower()
            if clave == "user-agent":
                if not leyendo_agentes:
                    agentes = []
                agentes.append(valor.lower())
                grupos.setdefault(valor.lower(), [])
                leyendo_agentes = True
            elif clave in ("allow", "disallow"):
                leyendo_agentes = False
                if valor:          # `Disallow:` vacío no prohíbe nada
                    for agente in agentes:
                        grupos[agente].append(Regla(clave == "allow", valor))
            # Otras claves (Sitemap, Crawl-delay…) no cambian los grupos.
        return cls(grupos)

    @classmethod
    def todo(cls, permitida: bool, motivo: str) -> "ReglasRobots":
        return cls(fijo=Decision(permitida, motivo))

    # --- decisión ----------------------------------------------------------------
    def grupo_para(self, agente: str) -> tuple[str, list[Regla]] | None:
        """Grupo que aplica al robot: el de su nombre o, si no existe, el de `*`."""
        nombre = re.split(r"[/\s]", agente.strip(), maxsplit=1)[0].lower()
        for clave in (nombre, "*"):
            if clave in self.grupos:
                return clave, self.grupos[clave]
        return None

    def decidir(self, agente: str, url: str) -> Decision:
        if self.fijo is not None:
            return self.fijo
        partes = urlsplit(url)
        ruta = _normalizar((partes.path or "/") + (f"?{partes.query}" if partes.query else ""))
        if ruta == "/robots.txt":
            return Decision(True, "/robots.txt siempre está permitida")
        grupo = self.grupo_para(agente)
        if grupo is None:
            return Decision(True, "ningún grupo aplica a este robot")
        nombre, reglas = grupo
        coinciden = [r for r in reglas if r.coincide(ruta)]
        if not coinciden:
            return Decision(True, f"ninguna regla del grupo '{nombre}' coincide")
        ganadora = max(coinciden, key=lambda r: (len(r.patron), r.permite))
        return Decision(ganadora.permite, f"grupo '{nombre}', regla '{ganadora}'", ganadora)

    def permite(self, agente: str, url: str) -> bool:
        return self.decidir(agente, url).permitida


def _normalizar(texto: str) -> str:
    """Unifica la codificación `%XX` para comparar rutas y patrones (RFC 9309, 2.2.2)."""
    return quote(unquote(texto), safe=_SEGUROS)
