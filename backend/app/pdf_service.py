"""Generación de proformas comerciales en PDF usando ReportLab."""

import io
from datetime import datetime
from typing import Any

from app.config import ahora_lima

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle


def generar_proforma_pdf(
    codigo_cotizacion: str,
    cliente_nombre: str,
    fecha_entrega: str,
    items: list[dict[str, Any]],
    subtotal: float,
    igv: float,
    total: float,
    estado: str = "APROBADA_AUTO",
    fecha_emision: datetime | None = None,
    dni_cliente: str = "",
    direccion_entrega: str = "",
) -> bytes:
    """Genera un documento PDF corporativo en memoria y retorna sus bytes."""
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        rightMargin=1.8 * cm,
        leftMargin=1.8 * cm,
        topMargin=1.6 * cm,
        bottomMargin=1.6 * cm,
        title=f"Cotización {codigo_cotizacion} - FerreMax Distribuciones S.A.C.",
    )

    styles = getSampleStyleSheet()
    titulo_style = ParagraphStyle(
        "FerreMaxTitulo",
        parent=styles["Heading1"],
        fontSize=16,
        leading=20,
        textColor=colors.HexColor("#1B365D"),
        spaceAfter=2,
    )
    subtitulo_style = ParagraphStyle(
        "FerreMaxSubtitulo",
        parent=styles["Normal"],
        fontSize=9,
        leading=12,
        textColor=colors.HexColor("#4A5568"),
    )
    seccion_style = ParagraphStyle(
        "FerreMaxSeccion",
        parent=styles["Heading2"],
        fontSize=11,
        leading=14,
        textColor=colors.HexColor("#1B365D"),
        spaceBefore=8,
        spaceAfter=6,
    )
    normal_style = ParagraphStyle(
        "FerreMaxNormal",
        parent=styles["Normal"],
        fontSize=9.5,
        leading=13,
        textColor=colors.HexColor("#1A202C"),
    )
    nota_style = ParagraphStyle(
        "FerreMaxNota",
        parent=styles["Normal"],
        fontSize=8.5,
        leading=12,
        textColor=colors.HexColor("#4A5568"),
    )

    emision = fecha_emision or ahora_lima()
    fecha_emision_str = emision.strftime("%d/%m/%Y %H:%M")

    elementos = []

    # Encabezado corporativo
    encabezado_data = [
        [
            Paragraph(
                "<b>FERREMAX DISTRIBUCIONES S.A.C.</b>",
                titulo_style,
            ),
            Paragraph(
                f"<b>PROFORMA COMERCIAL</b><br/>N° {codigo_cotizacion}",
                ParagraphStyle(
                    "ProformaBox",
                    parent=styles["Normal"],
                    fontSize=11,
                    leading=15,
                    alignment=2,
                    textColor=colors.HexColor("#1B365D"),
                ),
            ),
        ],
        [
            Paragraph(
                "RUC: 20608945123<br/>"
                "Av. Enrique Meiggs 1450, Zona Industrial - Chimbote<br/>"
                "Central de Pedidos: 943 812 509 | Horario: Lun - Sáb 8:00 AM a 6:00 PM",
                subtitulo_style,
            ),
            Paragraph(
                f"<b>Emisión:</b> {fecha_emision_str}<br/>"
                f"<b>Estado:</b> {'Cotización Aprobada por Asesor' if estado == 'APROBADA_MANUAL' else ('Cotización Vigente' if estado == 'APROBADA_AUTO' else estado)}",
                ParagraphStyle(
                    "MetaRight",
                    parent=styles["Normal"],
                    fontSize=9,
                    leading=12,
                    alignment=2,
                    textColor=colors.HexColor("#4A5568"),
                ),
            ),
        ],
    ]
    encabezado_table = Table(encabezado_data, colWidths=[11.4 * cm, 6.0 * cm])
    encabezado_table.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LINEBELOW", (0, 1), (-1, 1), 1.5, colors.HexColor("#D97706")),
                ("BOTTOMPADDING", (0, 1), (-1, 1), 10),
            ]
        )
    )
    elementos.append(encabezado_table)
    elementos.append(Spacer(1, 12))

    # Datos del cliente
    elementos.append(Paragraph("Datos del Cliente y Entrega", seccion_style))
    lineas_cliente = [f"<b>Cliente / Razón Social:</b> {cliente_nombre}"]
    if dni_cliente:
        lineas_cliente.append(f"<b>DNI:</b> {dni_cliente}")
    if direccion_entrega:
        lineas_cliente.append(f"<b>Dirección de Entrega:</b> {direccion_entrega}")

    cliente_data = [
        [
            Paragraph("<br/>".join(lineas_cliente), normal_style),
            Paragraph(
                f"<b>Fecha de Entrega:</b> {fecha_entrega or 'Por coordinar'}",
                normal_style,
            ),
        ]
    ]
    cliente_table = Table(cliente_data, colWidths=[10.0 * cm, 7.4 * cm])
    cliente_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#F7FAFC")),
                ("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor("#CBD5E0")),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                ("LEFTPADDING", (0, 0), (-1, -1), 8),
                ("RIGHTPADDING", (0, 0), (-1, -1), 8),
            ]
        )
    )
    elementos.append(cliente_table)
    elementos.append(Spacer(1, 14))

    # Tabla de detalle de materiales
    elementos.append(Paragraph("Detalle de Materiales Cotizados", seccion_style))
    filas_items = [
        ["SKU", "Descripción del Material", "Unidad", "Cant.", "V. Unit. (S/.)", "Subtotal (S/.)"]
    ]
    for item in items:
        filas_items.append(
            [
                str(item.get("sku", "")),
                Paragraph(str(item.get("nombre", item.get("producto_mencionado", ""))), normal_style),
                str(item.get("unidad", "Und")),
                str(item.get("cantidad", 0)),
                f"{float(item.get('valor_unitario', 0.0)):.2f}",
                f"{float(item.get('subtotal_item', 0.0)):.2f}",
            ]
        )

    tabla_items = Table(
        filas_items,
        colWidths=[2.5 * cm, 6.9 * cm, 2.0 * cm, 1.5 * cm, 2.2 * cm, 2.3 * cm],
        repeatRows=1,
    )
    tabla_items.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1B365D")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, 0), 9),
                ("ALIGN", (0, 0), (-1, 0), "CENTER"),
                ("FONTSIZE", (0, 1), (-1, -1), 9),
                ("ALIGN", (3, 1), (-1, -1), "RIGHT"),
                ("ALIGN", (2, 1), (2, -1), "CENTER"),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFC")]),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E0")),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    elementos.append(tabla_items)
    elementos.append(Spacer(1, 14))

    # Totales tributarios
    totales_data = [
        ["", "Subtotal (Base Imponible):", f"S/. {float(subtotal):.2f}"],
        ["", "IGV (18%):", f"S/. {float(igv):.2f}"],
        ["", "TOTAL A PAGAR:", f"S/. {float(total):.2f}"],
    ]
    tabla_totales = Table(totales_data, colWidths=[8.9 * cm, 5.2 * cm, 3.3 * cm])
    tabla_totales.setStyle(
        TableStyle(
            [
                ("ALIGN", (1, 0), (2, -1), "RIGHT"),
                ("FONTSIZE", (1, 0), (2, 1), 9.5),
                ("FONTNAME", (1, 2), (2, 2), "Helvetica-Bold"),
                ("FONTSIZE", (1, 2), (2, 2), 11),
                ("BACKGROUND", (1, 2), (2, 2), colors.HexColor("#FEF3C7")),
                ("TEXTCOLOR", (1, 2), (2, 2), colors.HexColor("#1B365D")),
                ("BOX", (1, 0), (2, 2), 0.6, colors.HexColor("#CBD5E0")),
                ("LINEABOVE", (1, 2), (2, 2), 1.0, colors.HexColor("#D97706")),
                ("TOPPADDING", (1, 0), (2, -1), 5),
                ("BOTTOMPADDING", (1, 0), (2, -1), 5),
                ("RIGHTPADDING", (1, 0), (2, -1), 8),
            ]
        )
    )
    elementos.append(tabla_totales)
    elementos.append(Spacer(1, 18))

    # Condiciones comerciales
    elementos.append(
        Paragraph(
            "<b>Condiciones Comerciales:</b><br/>"
            "• Validez de la presente cotización: <b>48 horas</b> desde su emisión.<br/>"
            "• Precios expresados en Soles (S/.) con desglose de IGV (18%).<br/>"
            "• Despachos sujetos a disponibilidad de ruta de Lunes a Sábado de 8:00 AM a 6:00 PM "
            "(no se realizan entregas domingos ni feriados).",
            nota_style,
        )
    )

    doc.build(elementos)
    pdf_bytes = buffer.getvalue()
    buffer.close()
    return pdf_bytes
