"""Pruebas unitarias de esquema JSON AnalisisPedidoIA y normalización de códigos."""

import sys
from datetime import date, datetime
from pathlib import Path

import pytest
from pydantic import ValidationError

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

from app.schemas import (
    AnalisisPedidoIA,
    ItemExtraido,
    generar_codigo_cotizacion,
    normalizar_codigo_cotizacion,
    validar_dni,
    validar_fecha_entrega,
)


def test_esquema_analisis_pedido_ia_valido():
    payload = {
        "intencion": "COTIZAR",
        "cliente_nombre": "Carlos Mendoza",
        "fecha_entrega": "07/12/2026",
        "codigo_cotizacion": "",
        "items": [
            {
                "sku": "CEM-SOL-42",
                "cantidad": 25,
                "producto_mencionado": "bolsas de cemento Sol",
            }
        ],
        "confianza": 0.96,
        "observacion_ambiguedad": "",
        "respuesta_html_telegram": "<b>Cotización recibida</b>",
    }
    modelo = AnalisisPedidoIA.model_validate(payload)
    assert modelo.intencion == "COTIZAR"
    assert len(modelo.items) == 1
    assert isinstance(modelo.items[0], ItemExtraido)
    assert modelo.confianza == 0.96


def test_esquema_analisis_rechaza_confianza_fuera_de_rango_e_intencion_invalida():
    base = {
        "intencion": "COTIZAR",
        "cliente_nombre": "Carlos",
        "fecha_entrega": "07/12/2026",
        "items": [],
        "confianza": 1.25,
        "observacion_ambiguedad": "",
        "respuesta_html_telegram": "Hola",
    }
    with pytest.raises(ValidationError):
        AnalisisPedidoIA.model_validate(base)

    base["confianza"] = 0.9
    base["intencion"] = "INTENCION_NO_VALIDA"
    with pytest.raises(ValidationError):
        AnalisisPedidoIA.model_validate(base)


@pytest.mark.parametrize(
    "entrada,esperado",
    [
        ("car 0612", "CAR-0612"),
        ("CAR0612", "CAR-0612"),
        ("car-0612", "CAR-0612"),
        ("  Car_0612 ", "CAR-0612"),
        ("CON-1511-2", "CON-1511-2"),
        ("car 0612 01", "CAR-0612-01"),
        ("CAR061203", "CAR-0612-03"),
        ("car-0612-02", "CAR-0612-02"),
    ],
)
def test_normalizar_codigo_cotizacion(entrada: str, esperado: str):
    assert normalizar_codigo_cotizacion(entrada) == esperado


def test_normalizar_codigo_invalido_lanza_error():
    with pytest.raises(ValueError):
        normalizar_codigo_cotizacion("12345")
    with pytest.raises(ValueError):
        normalizar_codigo_cotizacion("")


def test_generar_codigo_cotizacion_formato_xxx_ddmm():
    fecha = datetime(2026, 12, 6, 10, 30)
    assert generar_codigo_cotizacion("Carlos Pérez", fecha) == "CAR-0612-01"
    assert generar_codigo_cotizacion("Ángel Ramos", fecha) == "ANG-0612-01"
    assert generar_codigo_cotizacion("", fecha, correlativo=3) == "CLI-0612-03"


def test_validar_fecha_entrega_obligatoria_y_sin_domingos():
    ref = date(2026, 12, 6)  # Domingo
    ok_lunes, msg_lunes = validar_fecha_entrega("07/12/2026", fecha_referencia=ref)
    assert ok_lunes is True
    assert msg_lunes == "07/12/2026"

    ok_pend, _ = validar_fecha_entrega("Por coordinar", fecha_referencia=ref)
    assert ok_pend is False

    ok_vacio, _ = validar_fecha_entrega("", fecha_referencia=ref)
    assert ok_vacio is False

    # 13/12/2026 es domingo
    ok_dom, msg_dom = validar_fecha_entrega("13/12/2026", fecha_referencia=ref)
    assert ok_dom is False
    assert "domingo" in msg_dom.lower()


def test_esquema_acepta_intencion_aceptar_cot():
    modelo = AnalisisPedidoIA.model_validate(
        {
            "intencion": "ACEPTAR_COT",
            "cliente_nombre": "Carlos",
            "fecha_entrega": "",
            "codigo_cotizacion": "CAR-0612",
            "dni": "71234567",
            "nombre_completo": "Carlos Alberto Reyes",
            "direccion": "Av. Pardo 450, Chimbote",
            "items": [],
            "confianza": 0.99,
            "observacion_ambiguedad": "",
            "respuesta_html_telegram": "Confirmado",
        }
    )
    assert modelo.intencion == "ACEPTAR_COT"
    assert modelo.dni == "71234567"


def test_validar_dni_ocho_digitos():
    ok, limpio = validar_dni(" 71234567 ")
    assert ok is True
    assert limpio == "71234567"

    ok_corto, _ = validar_dni("1234567")
    assert ok_corto is False

    ok_letras, _ = validar_dni("7123456A")
    assert ok_letras is False
