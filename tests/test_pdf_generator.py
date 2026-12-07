"""Pruebas unitarias de generación válida de proformas PDF con ReportLab."""

import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

from app.pdf_service import generar_proforma_pdf


def test_generar_proforma_pdf_bytes_validos():
    items = [
        {
            "sku": "CEM-SOL-42",
            "nombre": "Cemento Portland Tipo I Sol (42.5 kg)",
            "unidad": "Bolsa",
            "cantidad": 25,
            "valor_unitario": 25.00,
            "subtotal_item": 625.00,
        },
        {
            "sku": "ARE-GRU-M3",
            "nombre": "Arena Gruesa Lavada de Cantera",
            "unidad": "m³",
            "cantidad": 2,
            "valor_unitario": 55.00,
            "subtotal_item": 110.00,
        },
    ]
    pdf_bytes = generar_proforma_pdf(
        codigo_cotizacion="CAR-0612",
        cliente_nombre="Carlos Mendoza",
        fecha_entrega="07/12/2026",
        items=items,
        subtotal=735.00,
        igv=132.30,
        total=867.30,
        estado="APROBADA_AUTO",
        fecha_emision=datetime(2026, 12, 6, 15, 0),
    )

    assert isinstance(pdf_bytes, bytes)
    assert len(pdf_bytes) > 1000
    assert pdf_bytes.startswith(b"%PDF-")
    assert b"%%EOF" in pdf_bytes[-64:]
