"""Modelos ORM SQLAlchemy para productos, cotizaciones, compras e historial."""

from sqlalchemy import JSON, Column, DateTime, ForeignKey, Integer, Numeric, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB

from app.database import Base


class Producto(Base):
    """Representa un material del catálogo oficial de FerreMax."""

    __tablename__ = "productos"

    sku = Column(String(20), primary_key=True, index=True)
    nombre = Column(String(150), nullable=False)
    unidad = Column(String(30), nullable=False)
    valor_unitario = Column(Numeric(10, 2), nullable=False)
    stock_actual = Column(Integer, nullable=False)
    stock_minimo = Column(Integer, nullable=False)


class Cotizacion(Base):
    """Representa una cotización comercial registrada y auditada."""

    __tablename__ = "cotizaciones"

    codigo_cotizacion = Column(String(15), primary_key=True, index=True)
    chat_id = Column(String(50), nullable=False, index=True)
    cliente_nombre = Column(String(120), nullable=False)
    fecha_entrega_solicitada = Column(String(60), nullable=True)
    items_json = Column(JSON().with_variant(JSONB, "postgresql"), nullable=False)
    subtotal = Column(Numeric(10, 2), nullable=False)
    igv = Column(Numeric(10, 2), nullable=False)
    total = Column(Numeric(10, 2), nullable=False)
    confianza_ia = Column(Numeric(4, 2), nullable=False)
    motivo_revision = Column(Text, nullable=True)
    nota_asesor = Column(Text, nullable=True)
    solicitud_cliente = Column(Text, nullable=True)
    dni_cliente = Column(String(15), nullable=True)
    nombre_completo_cliente = Column(String(150), nullable=True)
    direccion_entrega = Column(Text, nullable=True)
    estado = Column(String(30), nullable=False, index=True)
    creado_en = Column(DateTime, server_default=func.now())


class Compra(Base):
    """Representa una compra confirmada por el cliente tras aceptar su cotización."""

    __tablename__ = "compras"

    id = Column(Integer, primary_key=True, autoincrement=True)
    codigo_cotizacion = Column(
        String(15),
        ForeignKey("cotizaciones.codigo_cotizacion"),
        unique=True,
        nullable=False,
        index=True,
    )
    chat_id = Column(String(50), nullable=False, index=True)
    cliente_nombre = Column(String(120), nullable=False)
    dni_cliente = Column(String(15), nullable=True)
    nombre_completo_cliente = Column(String(150), nullable=True)
    direccion_entrega = Column(Text, nullable=True)
    fecha_entrega_confirmada = Column(String(30), nullable=False)
    items_json = Column(JSON().with_variant(JSONB, "postgresql"), nullable=False)
    subtotal = Column(Numeric(10, 2), nullable=False)
    igv = Column(Numeric(10, 2), nullable=False)
    total = Column(Numeric(10, 2), nullable=False)
    estado = Column(String(30), nullable=False, default="CONFIRMADA")
    confirmado_en = Column(DateTime, server_default=func.now())


class MensajeChat(Base):
    """Historial ligero por chat_id para mantener continuidad de fecha y aceptación."""

    __tablename__ = "mensajes_chat"

    id = Column(Integer, primary_key=True, autoincrement=True)
    chat_id = Column(String(50), nullable=False, index=True)
    rol = Column(String(20), nullable=False)
    contenido = Column(Text, nullable=False)
    creado_en = Column(DateTime, server_default=func.now())
