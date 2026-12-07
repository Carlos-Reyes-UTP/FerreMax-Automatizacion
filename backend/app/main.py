"""API REST principal de FerreMax Distribuciones S.A.C. (FastAPI)."""

import base64
import html
import re
from contextlib import asynccontextmanager
from typing import Any

import httpx
from fastapi import Depends, FastAPI, HTTPException
from sqlalchemy import text
from sqlalchemy.orm import Session

from app import gemini_service, pdf_service, pricing_service
from app.config import ahora_lima, get_settings
from app.database import Base, SessionLocal, engine, get_db
from app.models import Compra, Cotizacion, MensajeChat, Producto
from app.schemas import (
    ActualizarStockRequest,
    AnalisisPedidoIA,
    AprobarCotizacionRequest,
    CompraOut,
    CotizacionOut,
    DecisionCompraRequest,
    MensajeEntranteRequest,
    MensajeSalienteResponse,
    ProductoOut,
    generar_codigo_cotizacion,
    normalizar_codigo_cotizacion,
    validar_dni,
    validar_fecha_entrega,
)

settings = get_settings()


def _asegurar_esquema_bd() -> None:
    """Crea tablas nuevas y asegura columnas agregadas en bases existentes."""
    Base.metadata.create_all(bind=engine)
    if engine.dialect.name == "postgresql":
        alter_stmts = [
            "ALTER TABLE cotizaciones ALTER COLUMN fecha_entrega_solicitada TYPE VARCHAR(60)",
            "ALTER TABLE cotizaciones ADD COLUMN IF NOT EXISTS nota_asesor TEXT",
            "ALTER TABLE cotizaciones ADD COLUMN IF NOT EXISTS solicitud_cliente TEXT",
            "ALTER TABLE cotizaciones ADD COLUMN IF NOT EXISTS dni_cliente VARCHAR(15)",
            "ALTER TABLE cotizaciones ADD COLUMN IF NOT EXISTS nombre_completo_cliente VARCHAR(150)",
            "ALTER TABLE cotizaciones ADD COLUMN IF NOT EXISTS direccion_entrega TEXT",
            "ALTER TABLE compras ADD COLUMN IF NOT EXISTS dni_cliente VARCHAR(15)",
            "ALTER TABLE compras ADD COLUMN IF NOT EXISTS nombre_completo_cliente VARCHAR(150)",
            "ALTER TABLE compras ADD COLUMN IF NOT EXISTS direccion_entrega TEXT",
        ]
        with engine.begin() as conn:
            for stmt in alter_stmts:
                conn.execute(text(stmt))


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Inicializa el esquema complementario al arrancar el backend."""
    try:
        _asegurar_esquema_bd()
    except Exception:
        pass
    yield


app = FastAPI(
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
    description="Motor comercial de cotizaciones, compras e inventario.",
    lifespan=lifespan,
)


def _generar_codigo_unico(db: Session, cliente_nombre: str) -> str:
    """Genera un código XXX-DDMM-NN único verificando colisiones en PostgreSQL."""
    fecha_actual = ahora_lima()
    correlativo = 1
    while True:
        candidato = generar_codigo_cotizacion(
            cliente_nombre, fecha_actual, correlativo=correlativo
        )
        if not db.query(Cotizacion).filter(Cotizacion.codigo_cotizacion == candidato).first():
            return candidato
        correlativo += 1


def _extraer_codigo_en_texto(texto: str) -> str | None:
    """Extrae y normaliza un código XXX-DDMM(-NN) explícito desde el texto del usuario."""
    if not texto:
        return None
    match = re.search(r"\b([A-Za-z]{3}[\s\-_]*\d{4}(?:[\s\-_]*\d{1,3})?)\b", texto)
    if not match:
        return None
    try:
        return normalizar_codigo_cotizacion(match.group(1))
    except ValueError:
        return None


def _mensaje_inactiva(codigo: str) -> str:
    """Mensaje obligatorio de privacidad para cotizaciones inexistentes o canceladas."""
    return (
        f"No contamos con información sobre una cotización activa asociada al código {codigo}. "
        "Por favor, verifica que el código esté bien escrito o indícanos los materiales que deseas cotizar."
    )


def _limpiar_html_telegram(texto: str) -> str:
    """Convierte secuencias literales \\n en saltos de línea reales para Telegram HTML."""
    if not texto:
        return ""
    return texto.replace("\\r\\n", "\n").replace("\\n", "\n").replace("**", "")


def _formatear_html_catalogo(productos: list[Producto], cliente_nombre: str) -> str:
    """Construye el catálogo en formato Telegram HTML limpio con stock y precios vigentes."""
    saludo = (
        f"¡Hola, {html.escape(cliente_nombre)}!"
        if cliente_nombre and cliente_nombre != "Cliente"
        else "¡Hola!"
    )
    lineas = [
        f"{saludo} Aquí tienes nuestro catálogo oficial de materiales en "
        "<b>FerreMax Distribuciones S.A.C.</b> (Precios sujetos a IGV (18%)):\n"
    ]
    for prod in productos:
        lineas.append(
            f"• <b>{html.escape(prod.nombre)}</b> [SKU: <b>{html.escape(prod.sku)}</b>]: "
            f"S/. {float(prod.valor_unitario):.2f} por {html.escape(prod.unidad)} "
            f"(Stock: {prod.stock_actual})"
        )
    lineas.append("\n¿Qué materiales y cantidades deseas cotizar?")
    return "\n".join(lineas)


def _formatear_html_cotizacion_aprobada(
    codigo: str,
    cliente: str,
    fecha_entrega: str,
    subtotal: float,
    igv: float,
    total: float,
) -> str:
    """Construye el mensaje HTML de Telegram para cotización emitida con PDF."""
    return (
        "¡Tu cotización ha sido generada! Adjuntamos la proforma oficial en PDF.\n\n"
        f"• <b>Código de Cotización:</b> {html.escape(codigo)}\n"
        f"• <b>Cliente:</b> {html.escape(cliente)}\n"
        f"• <b>Entrega:</b> {html.escape(fecha_entrega)}\n"
        f"• <b>Subtotal:</b> S/. {subtotal:.2f}\n"
        f"• <b>IGV (18%):</b> S/. {igv:.2f}\n"
        f"• <b>Total a Pagar:</b> S/. {total:.2f}\n\n"
        "Si estás conforme con la proforma, confírmanos si deseas <b>aceptar la compra</b> "
        "para continuar con el registro de tus datos."
    )


def _formatear_html_consulta_estado(cot: Cotizacion) -> str:
    """Construye el mensaje HTML de Telegram para consulta de estado vigente."""
    mapa_estados = {
        "APROBADA_AUTO": "Cotización emitida (pendiente de aceptación de compra)",
        "APROBADA_MANUAL": "Cotización aprobada por asesor (pendiente de aceptación de compra)",
        "PENDIENTE_REVISION": "Cotización en revisión por asesor",
        "PENDIENTE_COMPRA": "Compra pendiente de aprobación por asesor",
        "COMPRADA": "Compra confirmada",
        "RECHAZADA": "Compra rechazada por asesor (pronto te contactaremos)",
    }
    estado_legible = mapa_estados.get(cot.estado, cot.estado)
    return (
        "Aquí tienes el detalle de tu cotización registrada:\n\n"
        f"• <b>Código de Cotización:</b> {html.escape(cot.codigo_cotizacion)}\n"
        f"• <b>Cliente:</b> {html.escape(cot.cliente_nombre)}\n"
        f"• <b>Estado:</b> {estado_legible}\n"
        f"• <b>Fecha de Entrega:</b> {html.escape(cot.fecha_entrega_solicitada or '')}\n"
        f"• <b>Total Cotizado (Inc. IGV):</b> S/. {float(cot.total):.2f}\n\n"
        "¿Deseas realizar alguna otra consulta sobre nuestros materiales?"
    )


def _validar_stock_disponible(
    items: list[dict[str, Any]],
    catalogo_por_sku: dict[str, Producto],
) -> None:
    """Valida que exista stock suficiente para todos los ítems sin descontarlo."""
    acumulado: dict[str, int] = {}
    for item in items:
        sku = item["sku"]
        cantidad = int(item["cantidad"])
        if sku not in catalogo_por_sku:
            raise HTTPException(
                status_code=400, detail=f"El SKU '{sku}' no existe en el catálogo."
            )
        acumulado[sku] = acumulado.get(sku, 0) + cantidad

    for sku, total_solicitado in acumulado.items():
        producto = catalogo_por_sku[sku]
        if producto.stock_actual < total_solicitado:
            raise HTTPException(
                status_code=400,
                detail=(
                    f"Stock insuficiente para {producto.nombre} ({sku}): "
                    f"solicitado {total_solicitado}, disponible {producto.stock_actual}."
                ),
            )


def _descontar_stock(
    items: list[dict[str, Any]],
    catalogo_por_sku: dict[str, Producto],
) -> None:
    """Valida y descuenta el stock de productos al confirmar una compra."""
    _validar_stock_disponible(items, catalogo_por_sku)
    for item in items:
        sku = item["sku"]
        cantidad = int(item["cantidad"])
        catalogo_por_sku[sku].stock_actual -= cantidad


def _guardar_historial(
    db: Session, chat_id: str, texto_usuario: str, respuesta_html: str
) -> None:
    """Persiste el intercambio reciente para continuidad de fecha y aceptación."""
    try:
        db.add(MensajeChat(chat_id=chat_id, rol="user", contenido=texto_usuario))
        db.add(MensajeChat(chat_id=chat_id, rol="assistant", contenido=respuesta_html))
        db.commit()
    except Exception:
        db.rollback()


def _obtener_historial(db: Session, chat_id: str, limite: int = 6) -> list[dict[str, str]]:
    """Obtiene los últimos mensajes del chat en orden cronológico."""
    try:
        filas = (
            db.query(MensajeChat)
            .filter(MensajeChat.chat_id == chat_id)
            .order_by(MensajeChat.id.desc())
            .limit(limite)
            .all()
        )
        return [{"rol": f.rol, "contenido": f.contenido} for f in reversed(filas)]
    except Exception:
        return []


def _limpiar_historial(db: Session, chat_id: str) -> None:
    """Reinicia el contexto reciente del chat para evitar cruces entre pedidos."""
    try:
        db.query(MensajeChat).filter(MensajeChat.chat_id == chat_id).delete()
        db.commit()
    except Exception:
        db.rollback()


@app.get("/health")
def health_check(db: Session = Depends(get_db)) -> dict[str, str]:
    """Verifica el estado del servicio backend y la conectividad con PostgreSQL."""
    try:
        db.execute(text("SELECT 1"))
    except Exception as exc:
        raise HTTPException(
            status_code=503, detail=f"Error de conexión a base de datos: {exc}"
        ) from exc
    return {
        "status": "ok",
        "database": "connected",
        "version": settings.APP_VERSION,
    }


@app.get("/api/v1/productos", response_model=list[ProductoOut])
def listar_productos(db: Session = Depends(get_db)) -> list[Producto]:
    """Retorna todos los productos del catálogo ordenados por SKU."""
    return db.query(Producto).order_by(Producto.sku.asc()).all()


@app.patch("/api/v1/productos/{sku}/stock", response_model=ProductoOut)
def actualizar_stock_producto(
    sku: str,
    payload: ActualizarStockRequest,
    db: Session = Depends(get_db),
) -> Producto:
    """Actualiza el stock disponible de un producto desde el panel."""
    producto = db.query(Producto).filter(Producto.sku == sku.upper()).first()
    if not producto:
        raise HTTPException(status_code=404, detail=f"Producto '{sku}' no encontrado.")
    producto.stock_actual = payload.stock_actual
    db.commit()
    db.refresh(producto)
    return producto


@app.get("/api/v1/cotizaciones", response_model=list[CotizacionOut])
def listar_cotizaciones(db: Session = Depends(get_db)) -> list[Cotizacion]:
    """Lista todas las cotizaciones ordenadas de la más reciente a la más antigua."""
    return db.query(Cotizacion).order_by(Cotizacion.creado_en.desc()).all()


@app.get("/api/v1/compras", response_model=list[CompraOut])
def listar_compras(db: Session = Depends(get_db)) -> list[Compra]:
    """Lista todas las compras confirmadas ordenadas de la más reciente a la más antigua."""
    return db.query(Compra).order_by(Compra.confirmado_en.desc()).all()


@app.post("/api/v1/mensaje", response_model=MensajeSalienteResponse)
def procesar_mensaje(
    payload: MensajeEntranteRequest,
    db: Session = Depends(get_db),
) -> MensajeSalienteResponse:
    """Orquesta el análisis con Gemini, validación comercial, BD y generación PDF."""
    productos = db.query(Producto).order_by(Producto.sku.asc()).all()
    catalogo_por_sku = {p.sku: p for p in productos}
    if payload.texto.strip().lower().startswith("/start"):
        _limpiar_historial(db, payload.chat_id)
    historial = _obtener_historial(db, payload.chat_id)

    try:
        analisis: AnalisisPedidoIA = gemini_service.analizar_mensaje(
            texto=payload.texto,
            cliente_nombre=payload.cliente_nombre,
            catalogo=productos,
            historial=historial,
        )
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Error al procesar el mensaje con Gemini: {exc}",
        ) from exc

    def _responder(
        accion: str,
        mensaje_html: str,
        codigo: str | None = None,
        pdf_base64: str | None = None,
        filename: str | None = None,
    ) -> MensajeSalienteResponse:
        _guardar_historial(db, payload.chat_id, payload.texto, mensaje_html)
        return MensajeSalienteResponse(
            accion=accion,  # type: ignore[arg-type]
            codigo=codigo,
            mensaje_html=mensaje_html,
            pdf_base64=pdf_base64,
            filename=filename,
        )

    # Flujo A: Consultar catálogo oficial desde PostgreSQL
    if analisis.intencion == "CONSULTAR_CATALOGO":
        return _responder(
            "ENVIAR_TEXTO",
            _formatear_html_catalogo(productos, payload.cliente_nombre),
        )

    # Flujo B: Solicitud de nueva cotización (se envía primero la proforma; la fecha se coordina al aceptar compra)
    if analisis.intencion == "COTIZAR":
        if not analisis.items:
            return _responder(
                "ENVIAR_TEXTO",
                _limpiar_html_telegram(analisis.respuesta_html_telegram),
            )

        fecha_cotizada = "Por coordinar en compra"
        if analisis.fecha_entrega and analisis.fecha_entrega.strip():
            fecha_valida, fecha_o_error = validar_fecha_entrega(analisis.fecha_entrega)
            if fecha_valida:
                fecha_cotizada = fecha_o_error

        nombre_cliente = (
            analisis.cliente_nombre.strip()
            if analisis.cliente_nombre
            and analisis.cliente_nombre.strip().lower() not in ("", "cliente")
            else payload.cliente_nombre
        )
        codigo = _generar_codigo_unico(db, nombre_cliente)

        evaluacion = pricing_service.evaluar_cotizacion(
            items_solicitados=analisis.items,
            catalogo_por_sku=catalogo_por_sku,
            confianza=analisis.confianza,
            umbral_confianza=settings.CONFIDENCE_THRESHOLD,
            observacion_ambiguedad=analisis.observacion_ambiguedad,
        )

        cotizacion = Cotizacion(
            codigo_cotizacion=codigo,
            chat_id=payload.chat_id,
            cliente_nombre=nombre_cliente,
            fecha_entrega_solicitada=fecha_cotizada,
            items_json=evaluacion["items_procesados"],
            subtotal=evaluacion["subtotal"],
            igv=evaluacion["igv"],
            total=evaluacion["total"],
            confianza_ia=round(analisis.confianza, 2),
            motivo_revision=evaluacion["motivo_revision"],
            solicitud_cliente=payload.texto,
            estado=evaluacion["estado"],
        )
        db.add(cotizacion)
        db.commit()

        if evaluacion["aprobada_auto"]:
            pdf_bytes = pdf_service.generar_proforma_pdf(
                codigo_cotizacion=codigo,
                cliente_nombre=nombre_cliente,
                fecha_entrega=fecha_cotizada,
                items=evaluacion["items_procesados"],
                subtotal=evaluacion["subtotal"],
                igv=evaluacion["igv"],
                total=evaluacion["total"],
                estado="APROBADA_AUTO",
            )
            pdf_b64 = base64.b64encode(pdf_bytes).decode("ascii")
            mensaje_html = _formatear_html_cotizacion_aprobada(
                codigo=codigo,
                cliente=nombre_cliente,
                fecha_entrega=fecha_cotizada,
                subtotal=evaluacion["subtotal"],
                igv=evaluacion["igv"],
                total=evaluacion["total"],
            )
            return _responder(
                "ENVIAR_PDF",
                mensaje_html,
                codigo=codigo,
                pdf_base64=pdf_b64,
                filename=f"Cotizacion_{codigo}.pdf",
            )

        mensaje_revision = (
            f"Hemos recibido tu solicitud bajo el código <b>{html.escape(codigo)}</b>. "
            "Debido a una validación especial de inventario o especificación técnica en tu pedido, "
            "un asesor comercial está revisando tu proforma en este momento y te enviará el PDF "
            "oficial por este mismo chat a la brevedad."
        )
        return _responder("ENVIAR_TEXTO", mensaje_revision, codigo=codigo)

    # Flujo F: Aceptar cotización -> deriva a supervisión obligatoria de compra (PENDIENTE_COMPRA)
    if analisis.intencion == "ACEPTAR_COT":
        cot: Cotizacion | None = None
        codigo_explicito = _extraer_codigo_en_texto(payload.texto)
        codigo_objetivo = codigo_explicito or ""

        if codigo_objetivo:
            cot = (
                db.query(Cotizacion)
                .filter(Cotizacion.codigo_cotizacion == codigo_objetivo)
                .first()
            )
            if not cot or cot.estado == "CANCELADA":
                return _responder("ENVIAR_TEXTO", _mensaje_inactiva(codigo_objetivo))
        else:
            cot = (
                db.query(Cotizacion)
                .filter(
                    Cotizacion.chat_id == payload.chat_id,
                    Cotizacion.estado.in_(["APROBADA_AUTO", "APROBADA_MANUAL"]),
                )
                .order_by(Cotizacion.creado_en.desc())
                .first()
            )
            if not cot:
                otra = (
                    db.query(Cotizacion)
                    .filter(
                        Cotizacion.chat_id == payload.chat_id,
                        Cotizacion.estado.in_(["PENDIENTE_REVISION", "PENDIENTE_COMPRA"]),
                    )
                    .order_by(Cotizacion.creado_en.desc())
                    .first()
                )
                if otra and otra.estado == "PENDIENTE_REVISION":
                    return _responder(
                        "ENVIAR_TEXTO",
                        f"Tu cotización <b>{html.escape(otra.codigo_cotizacion)}</b> aún se encuentra en "
                        "revisión por un asesor comercial. Apenas recibas el PDF aprobado podrás confirmar la compra.",
                        codigo=otra.codigo_cotizacion,
                    )
                if otra and otra.estado == "PENDIENTE_COMPRA":
                    return _responder(
                        "ENVIAR_TEXTO",
                        f"Tu solicitud de compra para la cotización <b>{html.escape(otra.codigo_cotizacion)}</b> "
                        "ya fue enviada y está siendo supervisada por un asesor comercial. Te notificaremos por este chat.",
                        codigo=otra.codigo_cotizacion,
                    )
                return _responder(
                    "ENVIAR_TEXTO",
                    "No encontramos una cotización vigente pendiente de confirmación en este chat. "
                    "Por favor indícanos el código de tu cotización o los materiales que deseas cotizar.",
                )

        if cot.estado == "PENDIENTE_REVISION":
            return _responder(
                "ENVIAR_TEXTO",
                f"La cotización <b>{html.escape(cot.codigo_cotizacion)}</b> todavía está en revisión por nuestro "
                "asesor comercial. Te enviaremos la proforma definitiva antes de confirmar la compra.",
                codigo=cot.codigo_cotizacion,
            )

        if cot.estado == "PENDIENTE_COMPRA":
            return _responder(
                "ENVIAR_TEXTO",
                f"Tu solicitud de compra para la cotización <b>{html.escape(cot.codigo_cotizacion)}</b> "
                "ya está en supervisión por un asesor comercial. Te confirmaremos por este chat a la brevedad.",
                codigo=cot.codigo_cotizacion,
            )

        if cot.estado == "COMPRADA":
            return _responder(
                "ENVIAR_TEXTO",
                f"La compra correspondiente a la cotización <b>{html.escape(cot.codigo_cotizacion)}</b> "
                f"ya fue confirmada anteriormente para entrega el <b>{html.escape(cot.fecha_entrega_solicitada or '')}</b>.",
                codigo=cot.codigo_cotizacion,
            )

        if cot.estado == "RECHAZADA":
            return _responder(
                "ENVIAR_TEXTO",
                f"La solicitud de compra de la cotización <b>{html.escape(cot.codigo_cotizacion)}</b> fue "
                "rechazada por nuestro asesor comercial. Pronto se comunicará contigo para solucionarlo.",
                codigo=cot.codigo_cotizacion,
            )

        errores_formato: list[str] = []

        if analisis.dni and analisis.dni.strip():
            dni_ok, dni_o_err = validar_dni(analisis.dni)
            if dni_ok:
                cot.dni_cliente = dni_o_err
            else:
                errores_formato.append(dni_o_err)

        if analisis.nombre_completo and analisis.nombre_completo.strip():
            nombre_comp = analisis.nombre_completo.strip()
            if len(nombre_comp) >= 4:
                cot.nombre_completo_cliente = nombre_comp

        if analisis.direccion and analisis.direccion.strip():
            dir_limpia = analisis.direccion.strip()
            if len(dir_limpia) >= 5:
                cot.direccion_entrega = dir_limpia

        if analisis.fecha_entrega and analisis.fecha_entrega.strip():
            fecha_ok, fecha_o_err = validar_fecha_entrega(analisis.fecha_entrega)
            if fecha_ok:
                cot.fecha_entrega_solicitada = fecha_o_err
            else:
                errores_formato.append(fecha_o_err)

        texto_actual = cot.solicitud_cliente or ""
        if payload.texto and payload.texto not in texto_actual:
            cot.solicitud_cliente = (
                f"{texto_actual}\nConfirmación del cliente: {payload.texto}".strip()
            )

        # Persistir avances parciales válidos aunque falte algún dato
        db.commit()

        if errores_formato:
            return _responder(
                "ENVIAR_TEXTO",
                "\n".join(errores_formato),
                codigo=cot.codigo_cotizacion,
            )

        fecha_valida, fecha_o_error = validar_fecha_entrega(cot.fecha_entrega_solicitada)

        # Verificar datos faltantes estrictamente en el orden solicitado:
        # 1. DNI, 2. Nombre Completo, 3. Dirección, 4. Fecha de Entrega
        faltantes: list[str] = []
        if not cot.dni_cliente:
            faltantes.append("1. <b>DNI</b> (8 dígitos)")
        if not cot.nombre_completo_cliente:
            faltantes.append("2. <b>Nombre Completo</b>")
        if not cot.direccion_entrega:
            faltantes.append("3. <b>Dirección</b>")
        if not fecha_valida:
            faltantes.append("4. <b>Fecha de Entrega</b> (lunes a sábado)")

        if faltantes:
            registrados: list[str] = []
            if cot.dni_cliente:
                registrados.append(f"• <b>DNI:</b> {html.escape(cot.dni_cliente)}")
            if cot.nombre_completo_cliente:
                registrados.append(
                    f"• <b>Nombre Completo:</b> {html.escape(cot.nombre_completo_cliente)}"
                )
            if cot.direccion_entrega:
                registrados.append(f"• <b>Dirección:</b> {html.escape(cot.direccion_entrega)}")
            if fecha_valida:
                registrados.append(f"• <b>Fecha de Entrega:</b> {html.escape(fecha_o_error)}")

            bloque_reg = (
                "Datos registrados hasta ahora:\n" + "\n".join(registrados) + "\n\n"
                if registrados
                else ""
            )
            mensaje_datos = (
                f"Para procesar tu solicitud de compra de la cotización <b>{html.escape(cot.codigo_cotizacion)}</b>, "
                f"{'por favor indícanos los datos faltantes en este orden' if registrados else 'por favor envíanos los siguientes datos en este orden'}:\n\n"
                + "\n".join(faltantes)
                + f"\n\n{bloque_reg}"
                "Puedes enviarlos todos juntos o uno por uno."
            )
            return _responder("ENVIAR_TEXTO", mensaje_datos, codigo=cot.codigo_cotizacion)

        # No se descuenta stock ni se registra Compra hasta que el supervisor humano apruebe en el panel
        try:
            _validar_stock_disponible(list(cot.items_json), catalogo_por_sku)
        except HTTPException as exc:
            return _responder(
                "ENVIAR_TEXTO",
                f"No pudimos enviar a compra la cotización <b>{html.escape(cot.codigo_cotizacion)}</b>: "
                f"{html.escape(str(exc.detail))}. Por favor solicita una nueva cotización ajustada.",
                codigo=cot.codigo_cotizacion,
            )

        cot.estado = "PENDIENTE_COMPRA"
        db.commit()
        _limpiar_historial(db, payload.chat_id)

        nombre_mostrar = cot.nombre_completo_cliente or cot.cliente_nombre
        mensaje_pendiente_compra = (
            "¡Gracias! Hemos recibido todos tus datos para la compra.\n\n"
            f"• <b>Código de Cotización:</b> {html.escape(cot.codigo_cotizacion)}\n"
            f"• <b>DNI:</b> {html.escape(cot.dni_cliente or '')}\n"
            f"• <b>Nombre Completo:</b> {html.escape(nombre_mostrar)}\n"
            f"• <b>Dirección:</b> {html.escape(cot.direccion_entrega or '')}\n"
            f"• <b>Fecha de Entrega:</b> {html.escape(fecha_o_error)}\n"
            f"• <b>Total Cotizado (Inc. IGV):</b> S/. {float(cot.total):.2f}\n\n"
            "Un asesor comercial está verificando tu pedido en este momento para emitir y confirmar tu compra. "
            "Te notificaremos por este chat en unos instantes."
        )
        return _responder("ENVIAR_TEXTO", mensaje_pendiente_compra, codigo=cot.codigo_cotizacion)

    # Flujo C: Consultar estado de cotización existente
    if analisis.intencion == "CONSULTAR_CITA_COT" and (
        analisis.codigo_cotizacion or _extraer_codigo_en_texto(payload.texto)
    ):
        codigo_raw = _extraer_codigo_en_texto(payload.texto) or analisis.codigo_cotizacion
        try:
            codigo_norm = normalizar_codigo_cotizacion(codigo_raw)
        except ValueError:
            return _responder("ENVIAR_TEXTO", _mensaje_inactiva(codigo_raw))
        cot = (
            db.query(Cotizacion)
            .filter(Cotizacion.codigo_cotizacion == codigo_norm)
            .first()
        )
        if not cot or cot.estado == "CANCELADA":
            return _responder("ENVIAR_TEXTO", _mensaje_inactiva(codigo_norm))
        return _responder(
            "ENVIAR_TEXTO",
            _formatear_html_consulta_estado(cot),
            codigo=cot.codigo_cotizacion,
        )

    # Flujo D: Modificar cotización pendiente
    if analisis.intencion == "MODIFICAR_COT" and (
        analisis.codigo_cotizacion or _extraer_codigo_en_texto(payload.texto)
    ):
        codigo_raw = _extraer_codigo_en_texto(payload.texto) or analisis.codigo_cotizacion
        try:
            codigo_norm = normalizar_codigo_cotizacion(codigo_raw)
        except ValueError:
            return _responder("ENVIAR_TEXTO", _mensaje_inactiva(codigo_raw))
        cot = (
            db.query(Cotizacion)
            .filter(Cotizacion.codigo_cotizacion == codigo_norm)
            .first()
        )
        if not cot or cot.estado == "CANCELADA":
            return _responder("ENVIAR_TEXTO", _mensaje_inactiva(codigo_norm))
        if cot.estado in ("APROBADA_AUTO", "APROBADA_MANUAL", "PENDIENTE_COMPRA", "COMPRADA", "RECHAZADA"):
            return _responder(
                "ENVIAR_TEXTO",
                f"La cotización <b>{html.escape(cot.codigo_cotizacion)}</b> ya fue emitida o confirmada "
                "y no puede editarse. Si deseas, indícame los nuevos materiales para generar "
                "una nueva proforma actualizada.",
                codigo=cot.codigo_cotizacion,
            )
        if cot.estado == "PENDIENTE_REVISION" and analisis.items:
            evaluacion = pricing_service.evaluar_cotizacion(
                items_solicitados=analisis.items,
                catalogo_por_sku=catalogo_por_sku,
                confianza=analisis.confianza,
                umbral_confianza=settings.CONFIDENCE_THRESHOLD,
                observacion_ambiguedad=analisis.observacion_ambiguedad,
            )
            cot.items_json = evaluacion["items_procesados"]
            cot.subtotal = evaluacion["subtotal"]
            cot.igv = evaluacion["igv"]
            cot.total = evaluacion["total"]
            cot.motivo_revision = evaluacion["motivo_revision"]
            db.commit()

        return _responder(
            "ENVIAR_TEXTO",
            _limpiar_html_telegram(analisis.respuesta_html_telegram),
            codigo=cot.codigo_cotizacion,
        )

    # Flujo E: Cancelar cotización (aplicando privacidad y doble confirmación)
    if analisis.intencion == "CANCELAR_COT" and (
        analisis.codigo_cotizacion or _extraer_codigo_en_texto(payload.texto)
    ):
        codigo_raw = _extraer_codigo_en_texto(payload.texto) or analisis.codigo_cotizacion
        try:
            codigo_norm = normalizar_codigo_cotizacion(codigo_raw)
        except ValueError:
            return _responder("ENVIAR_TEXTO", _mensaje_inactiva(codigo_raw))
        cot = (
            db.query(Cotizacion)
            .filter(Cotizacion.codigo_cotizacion == codigo_norm)
            .first()
        )
        if not cot or cot.estado == "CANCELADA":
            return _responder("ENVIAR_TEXTO", _mensaje_inactiva(codigo_norm))
        if cot.estado == "COMPRADA":
            return _responder(
                "ENVIAR_TEXTO",
                f"La cotización <b>{html.escape(cot.codigo_cotizacion)}</b> ya cuenta con una compra confirmada. "
                "Para gestionar anulación de pedidos confirmados comunícate al 943 812 509.",
                codigo=cot.codigo_cotizacion,
            )
        if "cancelada con éxito" in analisis.respuesta_html_telegram.lower():
            cot.estado = "CANCELADA"
            db.commit()
            _limpiar_historial(db, payload.chat_id)
        return _responder(
            "ENVIAR_TEXTO",
            _limpiar_html_telegram(analisis.respuesta_html_telegram),
            codigo=cot.codigo_cotizacion,
        )

    # Flujos SALUDO, FUERA_DOMINIO o solicitud de código pendiente
    return _responder(
        "ENVIAR_TEXTO",
        _limpiar_html_telegram(analisis.respuesta_html_telegram),
    )


@app.post("/api/v1/cotizaciones/{codigo}/aprobar")
def aprobar_cotizacion_manual(
    codigo: str,
    payload: AprobarCotizacionRequest | None = None,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Aprueba y envía la cotización revisada al cliente sin descontar stock hasta su confirmación."""
    try:
        codigo_norm = normalizar_codigo_cotizacion(codigo)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    cot = (
        db.query(Cotizacion)
        .filter(Cotizacion.codigo_cotizacion == codigo_norm)
        .first()
    )
    if not cot:
        raise HTTPException(
            status_code=404, detail=f"Cotización '{codigo_norm}' no encontrada."
        )
    if cot.estado == "CANCELADA":
        raise HTTPException(
            status_code=400, detail="No se puede aprobar una cotización cancelada."
        )
    if cot.estado in ("APROBADA_AUTO", "APROBADA_MANUAL", "COMPRADA"):
        raise HTTPException(
            status_code=400,
            detail=f"La cotización '{codigo_norm}' ya fue procesada anteriormente.",
        )

    fecha_objetivo = (
        payload.fecha_entrega_solicitada
        if payload and payload.fecha_entrega_solicitada is not None
        else cot.fecha_entrega_solicitada
    )
    fecha_final = "Por coordinar en compra"
    if (
        fecha_objetivo
        and fecha_objetivo.strip()
        and "por coordinar" not in fecha_objetivo.strip().lower()
    ):
        fecha_valida, fecha_o_error = validar_fecha_entrega(fecha_objetivo)
        if not fecha_valida:
            raise HTTPException(status_code=400, detail=fecha_o_error)
        fecha_final = fecha_o_error

    productos = db.query(Producto).all()
    catalogo_por_sku = {p.sku: p for p in productos}

    if payload and payload.items:
        evaluacion = pricing_service.evaluar_cotizacion(
            items_solicitados=[
                {"sku": i.sku, "cantidad": i.cantidad, "producto_mencionado": i.sku}
                for i in payload.items
            ],
            catalogo_por_sku=catalogo_por_sku,
            confianza=1.0,
            umbral_confianza=settings.CONFIDENCE_THRESHOLD,
        )
        items_finales = evaluacion["items_procesados"]
        subtotal = evaluacion["subtotal"]
        igv = evaluacion["igv"]
        total = evaluacion["total"]
    else:
        items_finales = list(cot.items_json)
        totales = pricing_service.calcular_totales(items_finales)
        subtotal = totales["subtotal"]
        igv = totales["igv"]
        total = totales["total"]

    # Verificar disponibilidad actual en almacén (el descuento ocurre recién cuando el cliente confirma compra)
    _validar_stock_disponible(items_finales, catalogo_por_sku)

    nota_asesor = (
        payload.mensaje_personalizado.strip()
        if payload and payload.mensaje_personalizado and payload.mensaje_personalizado.strip()
        else None
    )

    cot.fecha_entrega_solicitada = fecha_final
    cot.items_json = items_finales
    cot.subtotal = subtotal
    cot.igv = igv
    cot.total = total
    cot.estado = "APROBADA_MANUAL"
    cot.motivo_revision = None
    cot.nota_asesor = nota_asesor
    db.commit()
    db.refresh(cot)

    pdf_bytes = pdf_service.generar_proforma_pdf(
        codigo_cotizacion=cot.codigo_cotizacion,
        cliente_nombre=cot.cliente_nombre,
        fecha_entrega=fecha_final,
        items=items_finales,
        subtotal=subtotal,
        igv=igv,
        total=total,
        estado="APROBADA_MANUAL",
    )
    pdf_b64 = base64.b64encode(pdf_bytes).decode("ascii")
    filename = f"Cotizacion_{cot.codigo_cotizacion}.pdf"

    bloque_nota = ""
    if nota_asesor:
        bloque_nota = f"<b>Mensaje de nuestro asesor comercial:</b>\n{html.escape(nota_asesor)}\n\n"

    instruccion_cierre = (
        "Si estás conforme con la proforma, confírmanos si deseas <b>aceptar la compra</b> "
        "para continuar con el registro de tus datos."
    )

    mensaje_html = (
        f"{bloque_nota}"
        "¡Tu cotización ha sido revisada y aprobada por nuestro asesor comercial! "
        "Adjuntamos tu proforma oficial en PDF.\n\n"
        f"• <b>Código de Cotización:</b> {html.escape(cot.codigo_cotizacion)}\n"
        f"• <b>Cliente:</b> {html.escape(cot.cliente_nombre)}\n"
        f"• <b>Entrega:</b> {html.escape(fecha_final)}\n"
        f"• <b>Subtotal:</b> S/. {subtotal:.2f}\n"
        f"• <b>IGV (18%):</b> S/. {igv:.2f}\n"
        f"• <b>Total a Pagar:</b> S/. {total:.2f}\n\n"
        f"{instruccion_cierre}"
    )

    webhook_payload = {
        "chat_id": cot.chat_id,
        "codigo": cot.codigo_cotizacion,
        "cliente_nombre": cot.cliente_nombre,
        "mensaje_html": mensaje_html,
        "pdf_base64": pdf_b64,
        "filename": filename,
    }

    webhook_dispatched = False
    webhook_error = None
    try:
        with httpx.Client(timeout=10.0) as client:
            resp = client.post(settings.N8N_APPROVAL_WEBHOOK_URL, json=webhook_payload)
            resp.raise_for_status()
            webhook_dispatched = True
    except Exception as exc:
        webhook_error = str(exc)

    return {
        "status": "approved",
        "codigo": cot.codigo_cotizacion,
        "estado": cot.estado,
        "total": total,
        "filename": filename,
        "pdf_base64": pdf_b64,
        "webhook_dispatched": webhook_dispatched,
        "webhook_error": webhook_error,
    }


def _enviar_mensaje_telegram_directo(chat_id: str, mensaje_html: str) -> tuple[bool, str | None]:
    """Envía un mensaje de texto HTML al cliente usando la API oficial de Telegram."""
    if not settings.TELEGRAM_BOT_TOKEN:
        return False, "TELEGRAM_BOT_TOKEN no configurado."
    url = f"https://api.telegram.org/bot{settings.TELEGRAM_BOT_TOKEN}/sendMessage"
    try:
        with httpx.Client(timeout=10.0) as client:
            resp = client.post(
                url,
                json={"chat_id": chat_id, "text": mensaje_html, "parse_mode": "HTML"},
            )
            resp.raise_for_status()
        return True, None
    except Exception as exc:
        return False, str(exc)


@app.post("/api/v1/cotizaciones/{codigo}/decidir-compra")
def decidir_compra_supervisada(
    codigo: str,
    payload: DecisionCompraRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Permite al supervisor confirmar o rechazar una compra en estado PENDIENTE_COMPRA."""
    try:
        codigo_norm = normalizar_codigo_cotizacion(codigo)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    cot = (
        db.query(Cotizacion)
        .filter(Cotizacion.codigo_cotizacion == codigo_norm)
        .first()
    )
    if not cot:
        raise HTTPException(
            status_code=404, detail=f"Cotización '{codigo_norm}' no encontrada."
        )
    if cot.estado != "PENDIENTE_COMPRA":
        raise HTTPException(
            status_code=400,
            detail=f"La cotización '{codigo_norm}' no está pendiente de supervisión de compra (estado actual: {cot.estado}).",
        )

    nota_asesor = (
        payload.mensaje_personalizado.strip()
        if payload.mensaje_personalizado and payload.mensaje_personalizado.strip()
        else None
    )

    if payload.accion == "RECHAZAR":
        cot.estado = "RECHAZADA"
        cot.nota_asesor = nota_asesor
        db.commit()
        db.refresh(cot)

        bloque_nota = (
            f"<b>Mensaje del asesor comercial:</b>\n{html.escape(nota_asesor)}\n\n"
            if nota_asesor
            else ""
        )
        mensaje_rechazo = (
            f"Lamentamos informarte que nuestro asesor comercial ha rechazado tu solicitud de compra "
            f"correspondiente a la cotización <b>{html.escape(cot.codigo_cotizacion)}</b>.\n\n"
            f"{bloque_nota}"
            "Pronto un asesor se comunicará contigo para solucionar cualquier inconveniente ocasionado "
            "y brindarte una alternativa."
        )
        notificado, error_tg = _enviar_mensaje_telegram_directo(cot.chat_id, mensaje_rechazo)
        return {
            "status": "rejected",
            "codigo": cot.codigo_cotizacion,
            "estado": cot.estado,
            "notificado_cliente": notificado,
            "error_notificacion": error_tg,
        }

    # Confirmación explícita de compra por el supervisor -> descuenta stock y registra Compra
    fecha_objetivo = payload.fecha_entrega_confirmada or cot.fecha_entrega_solicitada
    fecha_valida, fecha_o_error = validar_fecha_entrega(fecha_objetivo)
    if not fecha_valida:
        raise HTTPException(status_code=400, detail=fecha_o_error)

    productos = db.query(Producto).all()
    catalogo_por_sku = {p.sku: p for p in productos}
    items_finales = list(cot.items_json)

    _descontar_stock(items_finales, catalogo_por_sku)

    compra_existente = (
        db.query(Compra)
        .filter(Compra.codigo_cotizacion == cot.codigo_cotizacion)
        .first()
    )
    if not compra_existente:
        compra = Compra(
            codigo_cotizacion=cot.codigo_cotizacion,
            chat_id=cot.chat_id,
            cliente_nombre=cot.nombre_completo_cliente or cot.cliente_nombre,
            dni_cliente=cot.dni_cliente,
            nombre_completo_cliente=cot.nombre_completo_cliente,
            direccion_entrega=cot.direccion_entrega,
            fecha_entrega_confirmada=fecha_o_error,
            items_json=items_finales,
            subtotal=cot.subtotal,
            igv=cot.igv,
            total=cot.total,
            estado="CONFIRMADA",
        )
        db.add(compra)

    cot.fecha_entrega_solicitada = fecha_o_error
    cot.estado = "COMPRADA"
    cot.nota_asesor = nota_asesor
    db.commit()
    db.refresh(cot)

    nombre_final = cot.nombre_completo_cliente or cot.cliente_nombre
    pdf_bytes = pdf_service.generar_proforma_pdf(
        codigo_cotizacion=cot.codigo_cotizacion,
        cliente_nombre=nombre_final,
        fecha_entrega=fecha_o_error,
        items=items_finales,
        subtotal=float(cot.subtotal),
        igv=float(cot.igv),
        total=float(cot.total),
        estado="COMPRA CONFIRMADA",
        dni_cliente=cot.dni_cliente or "",
        direccion_entrega=cot.direccion_entrega or "",
    )
    pdf_b64 = base64.b64encode(pdf_bytes).decode("ascii")
    filename = f"Compra_Confirmada_{cot.codigo_cotizacion}.pdf"

    bloque_nota = (
        f"<b>Mensaje de nuestro asesor comercial:</b>\n{html.escape(nota_asesor)}\n\n"
        if nota_asesor
        else ""
    )
    mensaje_html = (
        f"{bloque_nota}"
        "¡Tu compra ha sido validada y confirmada con éxito! Hemos separado el stock para tu pedido "
        "y adjuntamos tu comprobante en PDF.\n\n"
        f"• <b>Código de Compra / Cotización:</b> {html.escape(cot.codigo_cotizacion)}\n"
        f"• <b>DNI:</b> {html.escape(cot.dni_cliente or '')}\n"
        f"• <b>Nombre Completo:</b> {html.escape(nombre_final)}\n"
        f"• <b>Dirección:</b> {html.escape(cot.direccion_entrega or '')}\n"
        f"• <b>Fecha de entrega confirmada:</b> {html.escape(fecha_o_error)}\n"
        f"• <b>Subtotal:</b> S/. {float(cot.subtotal):.2f}\n"
        f"• <b>IGV (18%):</b> S/. {float(cot.igv):.2f}\n"
        f"• <b>Total Confirmado (Inc. IGV):</b> S/. {float(cot.total):.2f}\n\n"
        "Gracias por comprar en <b>FerreMax Distribuciones S.A.C.</b>"
    )

    webhook_payload = {
        "chat_id": cot.chat_id,
        "codigo": cot.codigo_cotizacion,
        "cliente_nombre": cot.cliente_nombre,
        "mensaje_html": mensaje_html,
        "pdf_base64": pdf_b64,
        "filename": filename,
    }
    webhook_dispatched = False
    webhook_error = None
    try:
        with httpx.Client(timeout=10.0) as client:
            resp = client.post(settings.N8N_APPROVAL_WEBHOOK_URL, json=webhook_payload)
            resp.raise_for_status()
            webhook_dispatched = True
    except Exception as exc:
        webhook_error = str(exc)

    return {
        "status": "confirmed",
        "codigo": cot.codigo_cotizacion,
        "estado": cot.estado,
        "total": float(cot.total),
        "filename": filename,
        "pdf_base64": pdf_b64,
        "webhook_dispatched": webhook_dispatched,
        "webhook_error": webhook_error,
    }
