"""Lógica de negocio para cálculo tributario (IGV 18%) y validación de inventario."""

from decimal import Decimal, ROUND_HALF_UP
from typing import Any

from app.schemas import ItemExtraido

IGV_RATE = Decimal("0.18")
CONFIDENCE_THRESHOLD = 0.85


def _redondear_2(valor: Decimal) -> float:
    """Redondea un Decimal exactamente a 2 decimales con ROUND_HALF_UP."""
    return float(valor.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _extraer_attr(obj: Any, campo: str) -> Any:
    """Lee un campo tanto de un modelo ORM como de un diccionario."""
    if isinstance(obj, dict):
        return obj[campo]
    return getattr(obj, campo)


def calcular_totales(items_valorizados: list[dict[str, Any]]) -> dict[str, float]:
    """Calcula subtotal, IGV (18%) y total a partir de ítems valorizados."""
    subtotal_dec = sum(
        (
            Decimal(str(item["valor_unitario"])) * Decimal(str(item["cantidad"]))
            for item in items_valorizados
        ),
        start=Decimal("0.00"),
    )
    subtotal_redondeado = Decimal(str(_redondear_2(subtotal_dec)))
    igv_dec = subtotal_redondeado * IGV_RATE
    igv_redondeado = Decimal(str(_redondear_2(igv_dec)))
    total_redondeado = subtotal_redondeado + igv_redondeado

    return {
        "subtotal": _redondear_2(subtotal_redondeado),
        "igv": _redondear_2(igv_redondeado),
        "total": _redondear_2(total_redondeado),
    }


def evaluar_cotizacion(
    items_solicitados: list[ItemExtraido | dict[str, Any]],
    catalogo_por_sku: dict[str, Any],
    confianza: float,
    umbral_confianza: float = CONFIDENCE_THRESHOLD,
    observacion_ambiguedad: str = "",
) -> dict[str, Any]:
    """Valida SKUs, stock disponible y umbral de confianza para una cotización.

    Retorna los ítems procesados, totales calculados, estado resultante
    ('APROBADA_AUTO' o 'PENDIENTE_REVISION') y el motivo de revisión si aplica.
    """
    motivos: list[str] = []
    if confianza < umbral_confianza:
        motivo_conf = (
            f"Confianza IA ({confianza:.2f}) inferior al umbral ({umbral_confianza:.2f})."
        )
        if observacion_ambiguedad and observacion_ambiguedad.strip():
            motivo_conf = f"{motivo_conf} {observacion_ambiguedad.strip()}"
        motivos.append(motivo_conf)

    if not items_solicitados:
        motivos.append("No se identificaron productos concretos en la solicitud.")

    items_procesados: list[dict[str, Any]] = []
    cantidades_acumuladas: dict[str, int] = {}

    for raw_item in items_solicitados:
        sku = (
            raw_item["sku"]
            if isinstance(raw_item, dict)
            else raw_item.sku
        ).strip().upper()
        cantidad = int(
            raw_item["cantidad"] if isinstance(raw_item, dict) else raw_item.cantidad
        )
        mencionado = (
            raw_item["producto_mencionado"]
            if isinstance(raw_item, dict)
            else raw_item.producto_mencionado
        )

        producto = catalogo_por_sku.get(sku)
        if producto is None:
            motivos.append(f"Producto no encontrado en catálogo oficial: '{mencionado}' (SKU: {sku}).")
            items_procesados.append(
                {
                    "sku": sku or "DESCONOCIDO",
                    "nombre": mencionado,
                    "unidad": "Und",
                    "cantidad": max(cantidad, 0),
                    "valor_unitario": 0.0,
                    "subtotal_item": 0.0,
                    "producto_mencionado": mencionado,
                }
            )
            continue

        if cantidad <= 0:
            motivos.append(
                f"Cantidad inválida o imprecisa ({cantidad}) para '{_extraer_attr(producto, 'nombre')}'."
            )

        cantidades_acumuladas[sku] = cantidades_acumuladas.get(sku, 0) + max(cantidad, 0)
        valor_unit = Decimal(str(_extraer_attr(producto, "valor_unitario")))
        subtotal_item = _redondear_2(valor_unit * Decimal(str(max(cantidad, 0))))

        items_procesados.append(
            {
                "sku": sku,
                "nombre": _extraer_attr(producto, "nombre"),
                "unidad": _extraer_attr(producto, "unidad"),
                "cantidad": max(cantidad, 0),
                "valor_unitario": _redondear_2(valor_unit),
                "subtotal_item": subtotal_item,
                "producto_mencionado": mencionado,
            }
        )

    for sku, total_solicitado in cantidades_acumuladas.items():
        producto = catalogo_por_sku[sku]
        stock_actual = int(_extraer_attr(producto, "stock_actual"))
        if total_solicitado > stock_actual:
            motivos.append(
                f"Stock insuficiente para {_extraer_attr(producto, 'nombre')} ({sku}): "
                f"solicitado {total_solicitado}, disponible {stock_actual}."
            )

    totales = calcular_totales(items_procesados)
    aprobada_auto = len(motivos) == 0 and len(items_procesados) > 0
    estado = "APROBADA_AUTO" if aprobada_auto else "PENDIENTE_REVISION"
    motivo_revision = " | ".join(dict.fromkeys(motivos)) if motivos else None

    return {
        "aprobada_auto": aprobada_auto,
        "estado": estado,
        "motivo_revision": motivo_revision,
        "items_procesados": items_procesados,
        "subtotal": totales["subtotal"],
        "igv": totales["igv"],
        "total": totales["total"],
    }
