"""Tests de /cmp (comparar dos modelos) y de los colores con su texto (SPEC v1.2)."""
from __future__ import annotations

import pytest

from copiloto import comparar, modelo, respuestas
from copiloto.comparar import Catalogo, Modelo


def _pagina(productos: list[tuple[str, str]], grupos: dict[str, list[bool]]) -> str:
    """HTML mínimo con la estructura de #backport-data de apple.com/es/<cat>/compare/."""
    celdas = "".join(f'<div data-type="products" id="{i}" class="cell-item">'
                     f'<div data-store-value="">{n}</div></div>' for i, n in productos)
    filas = ""
    for nombre, marcas in grupos.items():
        items = "".join(f'<div class="cell-item" data-true="{"true" if m else "false"}" '
                        f'data-type="featureItems" id="x{k}"></div>' for k, m in enumerate(marcas))
        filas += (f'<div class="backport-row"><div data-type="specs">Desplegar</div>'
                  f'<div data-type="features">{nombre}</div>{items}</div>')
    return (f'<html><body><div id="backport-data" style="display: none;"><div>'
            f'<div class="backport-row"><div class="holder"></div>{celdas}</div>{filas}'
            f'</div></div></body></html>')


MAC = _pagina([("a1", "MacBook Air de 13″ (M5)"), ("a2", "Mac Studio (M5 Ultra)"), ("a3", "MacBook Air (M1, 2020)")],
              {"Portátiles actuales": [True, False, False], "Ordenadores de mesa actuales": [False, True, False],
               "Portátiles anteriores": [False, False, True]})
MAC_SUP = {"a1": {"en": "MacBook-Air-M5"}, "a2": {"en": "Mac-Studio-M5-Ultra"}, "a3": {"en": "MacBook-Air-M1"}}

IPHONE = _pagina([("i1", "iPhone 18 Pro Max"), ("i2", "iPhone 18 Pro"), ("i3", "iPhone 17 Pro"), ("i4", "iPhone 17")],
                 {"Nuevos modelos de iPhone": [True, True, False, False]})
IPHONE_SUP = {"i1": {"en": "iphone-18-pro-max"}, "i2": {"en": "iphone-18-pro"},
              "i3": {"en": "iphone-17-pro"}, "i4": {"en": "iphone-17"}}
TIENDA_IPHONE = '<a href="/es/shop/buy-iphone/iphone-18-pro">x</a><a href="/es/shop/buy-iphone/iphone-17">y</a>'
TIENDA_MAC = ('<a href="/es/shop/buy-mac/studio-display">Studio Display Más de cerca Comprar</a>'
              '<a href="/es/shop/buy-mac/studio-display-xdr/vidrio">Studio\xa0Display XDR Comprar</a>'
              '<a href="/es/shop/buy-mac/imac">iMac</a>')


class CatalogoFalso(Catalogo):
    def __init__(self, listas: dict[str, list[Modelo]] | None = None, error: bool = False) -> None:
        super().__init__(cliente=object())
        self.listas, self.error, self.descargas = listas or {}, error, 0

    def _descargar(self, categoria: str) -> list[Modelo]:
        self.descargas += 1
        if self.error:
            raise ConnectionError("sin red")
        return self.listas.get(categoria, [])


MODELOS_MAC = [Modelo("MacBook Air de 13″ (M5)", "MacBook-Air-M5"), Modelo("iMac (M6, dos puertos)", "iMac-M6-2"),
               Modelo("Mac Studio (M5 Ultra)", "Mac-Studio-M5-Ultra")]


# ---------------------------------------------------------------- lectura de las páginas
@pytest.mark.ca("CA4.4")
def test_lee_los_modelos_y_su_identificador_de_la_pagina_de_comparacion():
    modelos = comparar.modelos_de_comparacion(MAC, MAC_SUP)
    assert [(m.nombre, m.clave) for m, _ in modelos] == [
        ("MacBook Air de 13″ (M5)", "MacBook-Air-M5"), ("Mac Studio (M5 Ultra)", "Mac-Studio-M5-Ultra"),
        ("MacBook Air (M1, 2020)", "MacBook-Air-M1")]
    assert modelos[2][1] == ["Portátiles anteriores"]
    assert comparar.modelos_de_comparacion("<html></html>", {}) == []


@pytest.mark.ca("CA4.4")
def test_solo_ofrece_los_modelos_que_se_venden_ahora():
    mac = comparar.a_la_venta("mac", comparar.modelos_de_comparacion(MAC, MAC_SUP), [])
    assert [m.clave for m in mac] == ["MacBook-Air-M5", "Mac-Studio-M5-Ultra"]       # sin el M1
    tienda = comparar.slugs_tienda(TIENDA_IPHONE, "iphone")
    assert tienda == ["iphone-18-pro", "iphone-17"]
    iphone = comparar.a_la_venta("iphone", comparar.modelos_de_comparacion(IPHONE, IPHONE_SUP), tienda)
    assert [m.clave for m in iphone] == ["iphone-18-pro-max", "iphone-18-pro", "iphone-17"]   # sin el 17 Pro
    pantallas = comparar.pantallas_de_tienda(TIENDA_MAC)
    assert [(m.nombre, m.clave) for m in pantallas] == [("Studio Display", "studio-display"),
                                                        ("Studio Display XDR", "studio-display-xdr")]


# ---------------------------------------------------------------- flujo con botones
@pytest.mark.ca("CA4.4")
def test_flujo_producto_modelo_modelo_y_enlace_de_apple():
    cat = CatalogoFalso({"mac": MODELOS_MAC})
    paso = comparar.inicio()
    assert [f[0][1] for f in paso.botones] == [f"cmp|{c}" for c in comparar.CATEGORIAS]
    assert {"iphone", "ipad", "mac", "pantallas", "watch", "airpods"} == set(comparar.CATEGORIAS)

    primero = comparar.siguiente("cmp|mac", cat)
    assert "Paso 2 de 3" in primero.texto and len(primero.botones) == 4           # 3 modelos + volver
    segundo = comparar.siguiente("cmp|mac|0", cat)
    assert "Paso 3 de 3" in segundo.texto and "MacBook Air de 13″ (M5)" in segundo.texto
    assert all(d != "cmp|mac|0|0" for f in segundo.botones for _, d in f)          # no se repite el primero
    final = comparar.siguiente("cmp|mac|0|2", cat)
    enlace = "https://www.apple.com/es/mac/compare/?modelList=MacBook-Air-M5,Mac-Studio-M5-Ultra"
    assert enlace in final.texto and final.botones[0][0] == ("🔗 Abrir la comparación", f"url:{enlace}")
    assert cat.descargas == 1                                                     # la lista queda en memoria


@pytest.mark.ca("CA4.4")
def test_pantallas_enlazan_a_la_pagina_de_pantallas_de_apple():
    cat = CatalogoFalso({"pantallas": comparar.pantallas_de_tienda(TIENDA_MAC)})
    final = comparar.siguiente("cmp|pantallas|0|1", cat)
    assert comparar.URL_PANTALLAS in final.texto and "buy-mac/studio-display-xdr" in final.texto


@pytest.mark.ca("CA4.4")
def test_callback_data_invalido_o_sin_red_no_lanza_excepciones():
    cat = CatalogoFalso({"mac": MODELOS_MAC})
    for datos in ("cmp|tostadora", "cmp|mac|9", "cmp|mac|a", "cmp|mac|1|1", "cmp|mac|0|1|2", "x"):
        assert "Paso 1 de 3" in comparar.siguiente(datos, cat).texto, datos
    assert "No pude leer" in comparar.siguiente("cmp|mac", CatalogoFalso(error=True)).texto
    largos = [len(d.encode()) for c in comparar.CATEGORIAS for f in comparar.siguiente(
        f"cmp|{c}|0", CatalogoFalso({c: MODELOS_MAC * 10})).botones for _, d in f]
    assert max(largos) <= 64                                                      # límite de Telegram


@pytest.mark.red
@pytest.mark.ca("CA4.4")
def test_red_modelos_reales_de_apple():
    cat = Catalogo()
    for categoria in comparar.CATEGORIAS:
        assert len(cat.modelos(categoria)) >= 2, categoria


# ---------------------------------------------------------------- colores con su texto
@pytest.mark.ca("CA4.3")
def test_cada_color_lleva_su_nombre_y_su_significado():
    assert set(modelo.SIGNIFICADO) == set(modelo.PRIORIDADES)
    assert modelo.etiqueta("seguridad") == "🔴 Seguridad"
    leyenda = modelo.leyenda()
    assert all(f"{modelo.etiqueta(p)}: {s}" in leyenda for p, s in modelo.SIGNIFICADO.items())
    ayuda = respuestas.ayuda()
    assert "Qué significa cada color" in ayuda and "versión de prueba" in ayuda
    alerta = respuestas.alerta({"id": 1, "prioridad": "seguridad", "titulo": "iOS 27.2.1", "url": ""})
    assert "🔴 Seguridad" in alerta and modelo.SIGNIFICADO["seguridad"] in alerta
