"""Esquemas Pydantic para Structured Outputs de Gemini, validación y API REST."""

import re
import unicodedata
from datetime import date, datetime
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

from app.config import ahora_lima


class ItemExtraido(BaseModel):
    """Ítem de material extraído por la IA a partir del mensaje del cliente."""

    sku: str = Field(..., description="Código SKU oficial del catálogo o 'DESCONOCIDO'")
    cantidad: int = Field(..., ge=0, description="Cantidad solicitada en enteros")
    producto_mencionado: str = Field(
        ..., description="Texto o producto mencionado literalmente por el cliente"
    )


class AnalisisPedidoIA(BaseModel):
    """Esquema estructurado obligatorio retornado por Google Gemini."""

    intencion: Literal[
        "SALUDO",
        "CONSULTAR_CATALOGO",
        "COTIZAR",
        "ACEPTAR_COT",
        "CONSULTAR_CITA_COT",
        "MODIFICAR_COT",
        "CANCELAR_COT",
        "FUERA_DOMINIO",
    ]
    cliente_nombre: str = Field(..., description="Nombre del cliente o razón social")
    fecha_entrega: str = Field(
        ..., description="Fecha resuelta DD/MM/AAAA o vacío si el cliente aún no la indicó"
    )
    codigo_cotizacion: str = Field(
        default="",
        description="Código de cotización normalizado XXX-DDMM si aplica al flujo",
    )
    dni: str = Field(
        default="",
        description="DNI de 8 dígitos si el cliente lo indicó explícitamente en su mensaje; vacío '' si no",
    )
    nombre_completo: str = Field(
        default="",
        description="Nombre y apellidos completos indicados explícitamente por el cliente para la compra; vacío '' si no",
    )
    direccion: str = Field(
        default="",
        description="Dirección exacta de entrega indicada por el cliente; vacío '' si no",
    )
    items: list[ItemExtraido] = Field(default_factory=list)
    confianza: float = Field(..., ge=0.0, le=1.0)
    observacion_ambiguedad: str = Field(
        default="",
        description="Debe quedar vacío '' cuando el pedido sea claro (confianza >= 0.85); "
        "solo describir motivo si hay ambigüedad real o confianza < 0.85.",
    )
    respuesta_html_telegram: str = Field(
        ..., description="Respuesta redactada estrictamente en formato Telegram HTML"
    )


def normalizar_codigo_cotizacion(codigo: str) -> str:
    """Normaliza un código de cotización libre al formato canónico XXX-DDMM o XXX-DDMM-NN.

    Acepta variantes como 'car 0612', 'CAR0612', 'car-0612-01', 'CAR061201', 'car 0612 3'.
    """
    if not codigo or not isinstance(codigo, str):
        raise ValueError("El código de cotización no puede estar vacío.")

    limpio = codigo.strip().upper()
    match = re.match(r"^([A-Z]{3})[\s\-_]*(\d{4})(?:[\s\-_]*(\d{1,3}))?$", limpio)
    if not match:
        raise ValueError(
            f"Formato de código inválido: '{codigo}'. Se esperaba XXX-DDMM o XXX-DDMM-NN."
        )
    prefijo, fecha, sufijo = match.groups()
    base = f"{prefijo}-{fecha}"
    return f"{base}-{sufijo}" if sufijo else base


def generar_codigo_cotizacion(
    cliente_nombre: str,
    fecha: Optional[datetime] = None,
    correlativo: int = 1,
) -> str:
    """Genera un código único en formato XXX-DDMM-NN a partir del nombre, fecha y correlativo."""
    fecha_ref = fecha or ahora_lima()
    nombre_normalizado = unicodedata.normalize("NFKD", cliente_nombre or "")
    solo_ascii = "".join(
        ch for ch in nombre_normalizado if not unicodedata.combining(ch)
    )
    solo_letras = re.sub(r"[^A-Za-z]", "", solo_ascii).upper()
    prefijo = solo_letras[:3] if len(solo_letras) >= 3 else "CLI"
    return f"{prefijo}-{fecha_ref.strftime('%d%m')}-{correlativo:02d}"


def validar_fecha_entrega(
    fecha_str: Optional[str], fecha_referencia: Optional[date] = None
) -> tuple[bool, str]:
    """Valida que exista una fecha de entrega coordinada en formato DD/MM/AAAA (Lunes a Sábado)."""
    if not fecha_str or not fecha_str.strip():
        return (
            False,
            "Para generar tu cotización necesitamos coordinar la fecha de entrega. "
            "Indícanos qué día deseas recibir los materiales (atendemos de lunes a sábado).",
        )

    texto = fecha_str.strip()
    if texto.lower() in ("por coordinar", "pendiente", "sin fecha", "none", "null"):
        return (
            False,
            "La fecha de entrega no puede quedar pendiente. Por favor indícanos el día "
            "deseado para tu entrega (de lunes a sábado).",
        )

    try:
        fecha_obj = datetime.strptime(texto, "%d/%m/%Y").date()
    except ValueError:
        return (
            False,
            "No pudimos interpretar la fecha de entrega. Indícanos una fecha válida en formato "
            "DD/MM/AAAA o un día concreto (de lunes a sábado).",
        )

    hoy = fecha_referencia or ahora_lima().date()
    if fecha_obj < hoy:
        return (
            False,
            f"La fecha {texto} ya pasó. Por favor indícanos una fecha vigente (de lunes a sábado).",
        )

    if fecha_obj.weekday() == 6:
        return (
            False,
            f"El {texto} es domingo y no realizamos despachos domingos ni feriados. "
            "Por favor indícanos una fecha entre lunes y sábado.",
        )

    return True, fecha_obj.strftime("%d/%m/%Y")


def validar_dni(dni_str: Optional[str]) -> tuple[bool, str]:
    """Valida que el DNI tenga exactamente 8 dígitos numéricos."""
    if not dni_str or not dni_str.strip():
        return False, "El DNI no puede estar vacío."
    limpio = re.sub(r"[\s\-]", "", dni_str.strip())
    if not re.fullmatch(r"\d{8}", limpio):
        return (
            False,
            "El DNI ingresado no es válido. Por favor indica un número de DNI de exactamente 8 dígitos.",
        )
    return True, limpio


class MensajeEntranteRequest(BaseModel):
    """Payload recibido desde n8n cuando llega un mensaje de Telegram."""

    chat_id: str
    cliente_nombre: str = "Cliente"
    texto: str


class MensajeSalienteResponse(BaseModel):
    """Respuesta del backend hacia n8n indicando si enviar PDF o texto."""

    accion: Literal["ENVIAR_PDF", "ENVIAR_TEXTO"]
    codigo: Optional[str] = None
    mensaje_html: str
    pdf_base64: Optional[str] = None
    filename: Optional[str] = None


class ItemAprobacion(BaseModel):
    """Ítem editable al aprobar manualmente una cotización desde el panel."""

    sku: str
    cantidad: int = Field(..., gt=0)


class AprobarCotizacionRequest(BaseModel):
    """Payload opcional enviado por el panel al aprobar una cotización."""

    items: Optional[list[ItemAprobacion]] = None
    fecha_entrega_solicitada: Optional[str] = None
    mensaje_personalizado: Optional[str] = None


class DecisionCompraRequest(BaseModel):
    """Payload enviado por el supervisor para confirmar o rechazar una compra pendiente."""

    accion: Literal["CONFIRMAR", "RECHAZAR"]
    mensaje_personalizado: Optional[str] = None
    fecha_entrega_confirmada: Optional[str] = None


class ActualizarStockRequest(BaseModel):
    """Payload para actualizar o reponer el stock de un producto."""

    stock_actual: int = Field(..., ge=0)


class ProductoOut(BaseModel):
    """Representación serializada de un producto del catálogo."""

    sku: str
    nombre: str
    unidad: str
    valor_unitario: float
    stock_actual: int
    stock_minimo: int

    model_config = ConfigDict(from_attributes=True)


class CotizacionOut(BaseModel):
    """Representación serializada de una cotización."""

    codigo_cotizacion: str
    chat_id: str
    cliente_nombre: str
    fecha_entrega_solicitada: Optional[str] = None
    items_json: list[dict[str, Any]]
    subtotal: float
    igv: float
    total: float
    confianza_ia: float
    motivo_revision: Optional[str] = None
    nota_asesor: Optional[str] = None
    solicitud_cliente: Optional[str] = None
    dni_cliente: Optional[str] = None
    nombre_completo_cliente: Optional[str] = None
    direccion_entrega: Optional[str] = None
    estado: str
    creado_en: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)


class CompraOut(BaseModel):
    """Representación serializada de una compra confirmada."""

    id: int
    codigo_cotizacion: str
    chat_id: str
    cliente_nombre: str
    dni_cliente: Optional[str] = None
    nombre_completo_cliente: Optional[str] = None
    direccion_entrega: Optional[str] = None
    fecha_entrega_confirmada: str
    items_json: list[dict[str, Any]]
    subtotal: float
    igv: float
    total: float
    estado: str
    confirmado_en: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)
