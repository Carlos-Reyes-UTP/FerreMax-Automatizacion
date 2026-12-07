"""Servicio de integración con Google Gemini API y Structured Outputs."""

import time
from datetime import datetime
from typing import Any

from google import genai
from google.genai import types

from app.config import ahora_lima, get_settings, load_system_prompt
from app.schemas import AnalisisPedidoIA


def _formatear_catalogo(catalogo: list[Any]) -> str:
    """Convierte el catálogo de PostgreSQL a texto legible para el contexto de Gemini."""
    if not catalogo:
        return "Catálogo vacío."
    lineas = []
    for prod in catalogo:
        sku = prod["sku"] if isinstance(prod, dict) else prod.sku
        nombre = prod["nombre"] if isinstance(prod, dict) else prod.nombre
        unidad = prod["unidad"] if isinstance(prod, dict) else prod.unidad
        valor = prod["valor_unitario"] if isinstance(prod, dict) else prod.valor_unitario
        stock = prod["stock_actual"] if isinstance(prod, dict) else prod.stock_actual
        lineas.append(
            f"- {nombre} [SKU: {sku}] | Unidad: {unidad} | "
            f"Valor Venta (sin IGV): S/. {float(valor):.2f} | Stock disponible: {int(stock)}"
        )
    return "\n".join(lineas)


def _formatear_historial(historial: list[dict[str, str]] | None) -> str:
    """Formatea los últimos turnos de la conversación para continuidad de contexto."""
    if not historial:
        return "Sin mensajes previos recientes."
    lineas = []
    for msg in historial:
        rol = "Cliente" if msg.get("rol") == "user" else "Asistente"
        lineas.append(f"- {rol}: {msg.get('contenido', '')}")
    return "\n".join(lineas)


def construir_prompt_usuario(
    texto: str,
    cliente_nombre: str,
    catalogo: list[Any],
    ahora: datetime | None = None,
    historial: list[dict[str, str]] | None = None,
) -> str:
    """Construye el mensaje enriquecido con fecha/hora actual, historial y stock en tiempo real."""
    fecha_actual = ahora or ahora_lima()
    dias_es = [
        "Lunes",
        "Martes",
        "Miércoles",
        "Jueves",
        "Viernes",
        "Sábado",
        "Domingo",
    ]
    dia_nombre = dias_es[fecha_actual.weekday()]
    catalogo_txt = _formatear_catalogo(catalogo)
    historial_txt = _formatear_historial(historial)

    return (
        f"[FECHA Y HORA ACTUAL DE HOY: {fecha_actual.strftime('%d/%m/%Y %H:%M')} ({dia_nombre})]\n"
        f"[CLIENTE REPORTADO POR TELEGRAM: {cliente_nombre}]\n"
        f"[CATÁLOGO Y STOCK EN TIEMPO REAL DESDE POSTGRESQL]:\n{catalogo_txt}\n\n"
        f"[HISTORIAL RECIENTE DEL CHAT]:\n{historial_txt}\n\n"
        f"[MENSAJE ACTUAL DEL CLIENTE]:\n{texto}"
    )


def analizar_mensaje(
    texto: str,
    cliente_nombre: str,
    catalogo: list[Any],
    historial: list[dict[str, str]] | None = None,
) -> AnalisisPedidoIA:
    """Envía el mensaje del cliente a Gemini y retorna el análisis estructurado JSON."""
    settings = get_settings()
    if not settings.GEMINI_API_KEY:
        raise RuntimeError(
            "GEMINI_API_KEY no está configurada en las variables de entorno."
        )

    system_instruction = load_system_prompt()
    prompt_usuario = construir_prompt_usuario(
        texto=texto,
        cliente_nombre=cliente_nombre,
        catalogo=catalogo,
        historial=historial,
    )

    client = genai.Client(api_key=settings.GEMINI_API_KEY)
    config = types.GenerateContentConfig(
        system_instruction=system_instruction,
        response_mime_type="application/json",
        response_schema=AnalisisPedidoIA,
        temperature=0.1,
    )

    last_exc: Exception | None = None
    response = None
    for intento in range(3):
        try:
            response = client.models.generate_content(
                model=settings.GEMINI_MODEL,
                contents=prompt_usuario,
                config=config,
            )
            break
        except Exception as exc:
            last_exc = exc
            msg = str(exc)
            if intento < 2 and ("503" in msg or "429" in msg or "UNAVAILABLE" in msg):
                time.sleep(1.5 * (intento + 1))
                continue
            raise

    if response is None and last_exc is not None:
        raise last_exc

    if getattr(response, "parsed", None) is not None:
        parsed = response.parsed
        if isinstance(parsed, AnalisisPedidoIA):
            return parsed
        return AnalisisPedidoIA.model_validate(parsed)

    if response.text:
        return AnalisisPedidoIA.model_validate_json(response.text)

    raise RuntimeError("Gemini no devolvió contenido estructurado válido.")
