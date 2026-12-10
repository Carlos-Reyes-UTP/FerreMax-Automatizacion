"""Pruebas unitarias de cálculo de IGV (18%), redondeo y validación de stock."""

import sys
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.config import ahora_lima
from app.database import Base, get_db
from app.main import app
from app.models import Compra, Cotizacion, Producto
from app.pricing_service import calcular_totales, evaluar_cotizacion
from app.schemas import AnalisisPedidoIA, ItemExtraido


def _proxima_fecha_habil(dias_adelante: int = 1) -> str:
    """Retorna una fecha futura válida (lunes a sábado) en formato DD/MM/AAAA."""
    fecha = ahora_lima().date() + timedelta(days=dias_adelante)
    if fecha.weekday() == 6:  # Domingo
        fecha += timedelta(days=1)
    return fecha.strftime("%d/%m/%Y")


def _catalogo_prueba() -> dict[str, dict]:
    return {
        "CEM-SOL-42": {
            "sku": "CEM-SOL-42",
            "nombre": "Cemento Portland Tipo I Sol (42.5 kg)",
            "unidad": "Bolsa",
            "valor_unitario": 25.00,
            "stock_actual": 500,
            "stock_minimo": 80,
        },
        "FIE-COR-38": {
            "sku": "FIE-COR-38",
            "nombre": 'Fierro Corrugado ASTM A615 3/8" x 9m',
            "unidad": "Varilla",
            "valor_unitario": 18.50,
            "stock_actual": 400,
            "stock_minimo": 70,
        },
        "LAD-KIN-18": {
            "sku": "LAD-KIN-18",
            "nombre": "Ladrillo King Kong 18 Huecos Tipo IV",
            "unidad": "Millar",
            "valor_unitario": 650.00,
            "stock_actual": 45,
            "stock_minimo": 10,
        },
    }


def test_calculo_igv_18_porciento_exacto_y_redondeo():
    items = [
        {"valor_unitario": 25.00, "cantidad": 10},  # 250.00
        {"valor_unitario": 18.50, "cantidad": 1},   # 18.50
    ]
    totales = calcular_totales(items)
    assert totales["subtotal"] == 268.50
    assert totales["igv"] == 48.33
    assert totales["total"] == 316.83


def test_redondeo_dos_decimales_half_up():
    # 1.11 * 0.18 = 0.1998 -> 0.20
    totales = calcular_totales([{"valor_unitario": 1.11, "cantidad": 1}])
    assert totales["subtotal"] == 1.11
    assert totales["igv"] == 0.20
    assert totales["total"] == 1.31


def test_aprobacion_automatica_con_confianza_y_stock_suficiente():
    catalogo = _catalogo_prueba()
    items = [
        ItemExtraido(sku="CEM-SOL-42", cantidad=20, producto_mencionado="cemento sol"),
        ItemExtraido(sku="FIE-COR-38", cantidad=10, producto_mencionado="fierro 3/8"),
    ]
    res = evaluar_cotizacion(items, catalogo, confianza=0.95)
    assert res["aprobada_auto"] is True
    assert res["estado"] == "APROBADA_AUTO"
    assert res["motivo_revision"] is None
    assert res["subtotal"] == 685.00
    assert res["igv"] == 123.30
    assert res["total"] == 808.30


def test_bloqueo_automatico_cuando_cantidad_supera_stock():
    catalogo = _catalogo_prueba()
    items = [
        ItemExtraido(sku="LAD-KIN-18", cantidad=60, producto_mencionado="ladrillos king kong")
    ]
    res = evaluar_cotizacion(items, catalogo, confianza=0.98)
    assert res["aprobada_auto"] is False
    assert res["estado"] == "PENDIENTE_REVISION"
    assert "Stock insuficiente" in (res["motivo_revision"] or "")


def test_bloqueo_automatico_por_baja_confianza_o_sku_desconocido():
    catalogo = _catalogo_prueba()
    items = [
        ItemExtraido(sku="CEM-SOL-42", cantidad=5, producto_mencionado="cemento"),
    ]
    res_baja = evaluar_cotizacion(
        items,
        catalogo,
        confianza=0.72,
        observacion_ambiguedad="Cantidad aproximada",
    )
    assert res_baja["aprobada_auto"] is False
    assert res_baja["estado"] == "PENDIENTE_REVISION"
    assert "Confianza IA" in (res_baja["motivo_revision"] or "")

    items_desc = [
        ItemExtraido(sku="DESCONOCIDO", cantidad=2, producto_mencionado="clavos de acero")
    ]
    res_desc = evaluar_cotizacion(items_desc, catalogo, confianza=0.90)
    assert res_desc["aprobada_auto"] is False
    assert res_desc["estado"] == "PENDIENTE_REVISION"
    assert "no encontrado" in (res_desc["motivo_revision"] or "").lower()


def test_observacion_benigna_con_confianza_alta_no_bloquea_automatizacion():
    catalogo = _catalogo_prueba()
    items = [
        ItemExtraido(sku="CEM-SOL-42", cantidad=10, producto_mencionado="bolsas cemento sol")
    ]
    res = evaluar_cotizacion(
        items,
        catalogo,
        confianza=0.99,
        observacion_ambiguedad="Ninguna observación adicional.",
    )
    assert res["aprobada_auto"] is True
    assert res["estado"] == "APROBADA_AUTO"
    assert res["motivo_revision"] is None


def test_flujo_cotizacion_no_descuenta_stock_hasta_aceptacion_compra(monkeypatch):
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSession = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    Base.metadata.create_all(bind=engine)

    def override_get_db():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    with TestingSession() as db:
        db.add(
            Producto(
                sku="CEM-SOL-42",
                nombre="Cemento Portland Tipo I Sol (42.5 kg)",
                unidad="Bolsa",
                valor_unitario=25.00,
                stock_actual=100,
                stock_minimo=20,
            )
        )
        db.commit()

    app.dependency_overrides[get_db] = override_get_db
    try:
        # Paso 1: Cotización sin fecha -> envía PDF inmediatamente, NO descuenta stock
        monkeypatch.setattr(
            "app.gemini_service.analizar_mensaje",
            lambda **kwargs: AnalisisPedidoIA(
                intencion="COTIZAR",
                cliente_nombre="Carlos",
                fecha_entrega="",
                items=[
                    ItemExtraido(
                        sku="CEM-SOL-42",
                        cantidad=10,
                        producto_mencionado="bolsas de cemento Sol",
                    )
                ],
                confianza=0.98,
                observacion_ambiguedad="",
                respuesta_html_telegram="ok",
            ),
        )
        client = TestClient(app)
        resp_cot = client.post(
            "/api/v1/mensaje",
            json={"chat_id": "123", "cliente_nombre": "Carlos", "texto": "10 bolsas de cemento sol"},
        )
        assert resp_cot.status_code == 200
        data_cot = resp_cot.json()
        assert data_cot["accion"] == "ENVIAR_PDF"
        codigo = data_cot["codigo"]

        with TestingSession() as db:
            prod = db.query(Producto).filter(Producto.sku == "CEM-SOL-42").first()
            assert prod.stock_actual == 100
            assert db.query(Compra).count() == 0

        # Paso 2: Cliente acepta sin datos -> pide DNI, Nombre Completo, Dirección y Fecha en orden
        monkeypatch.setattr(
            "app.gemini_service.analizar_mensaje",
            lambda **kwargs: AnalisisPedidoIA(
                intencion="ACEPTAR_COT",
                cliente_nombre="Carlos",
                fecha_entrega="",
                codigo_cotizacion=codigo,
                items=[],
                confianza=0.99,
                observacion_ambiguedad="",
                respuesta_html_telegram="ok",
            ),
        )
        resp_sin_datos = client.post(
            "/api/v1/mensaje",
            json={"chat_id": "123", "cliente_nombre": "Carlos", "texto": "acepto"},
        )
        assert resp_sin_datos.status_code == 200
        html_datos = resp_sin_datos.json()["mensaje_html"]
        assert html_datos.index("DNI") < html_datos.index("Nombre Completo") < html_datos.index("Dirección") < html_datos.index("Fecha de Entrega")

        # Paso 2b: Cliente envía solo DNI y Nombre Completo -> los guarda y pide Dirección y Fecha
        monkeypatch.setattr(
            "app.gemini_service.analizar_mensaje",
            lambda **kwargs: AnalisisPedidoIA(
                intencion="ACEPTAR_COT",
                cliente_nombre="Carlos",
                fecha_entrega="",
                codigo_cotizacion="",
                dni="71234567",
                nombre_completo="Carlos Alberto Reyes",
                direccion="",
                items=[],
                confianza=0.99,
                observacion_ambiguedad="",
                respuesta_html_telegram="ok",
            ),
        )
        resp_parcial = client.post(
            "/api/v1/mensaje",
            json={"chat_id": "123", "cliente_nombre": "Carlos", "texto": "71234567, Carlos Alberto Reyes"},
        )
        assert resp_parcial.status_code == 200
        html_parcial = resp_parcial.json()["mensaje_html"]
        assert "71234567" in html_parcial
        assert "Carlos Alberto Reyes" in html_parcial
        assert "Dirección" in html_parcial
        assert "Fecha de Entrega" in html_parcial

        with TestingSession() as db:
            prod = db.query(Producto).filter(Producto.sku == "CEM-SOL-42").first()
            assert prod.stock_actual == 100
            assert db.query(Compra).count() == 0

        # Paso 3: Cliente envía Dirección y Fecha de Entrega -> pasa a PENDIENTE_COMPRA sin descontar stock
        fecha_entrega = _proxima_fecha_habil()
        monkeypatch.setattr(
            "app.gemini_service.analizar_mensaje",
            lambda **kwargs: AnalisisPedidoIA(
                intencion="ACEPTAR_COT",
                cliente_nombre="Carlos",
                fecha_entrega=fecha_entrega,
                codigo_cotizacion="",
                dni="",
                nombre_completo="",
                direccion="Av. Pardo 450, Chimbote",
                items=[],
                confianza=0.99,
                observacion_ambiguedad="",
                respuesta_html_telegram="ok",
            ),
        )
        resp_pend = client.post(
            "/api/v1/mensaje",
            json={"chat_id": "123", "cliente_nombre": "Carlos", "texto": "Av. Pardo 450, Chimbote para mañana"},
        )
        assert resp_pend.status_code == 200
        assert "verificando tu pedido" in resp_pend.json()["mensaje_html"].lower()

        with TestingSession() as db:
            prod = db.query(Producto).filter(Producto.sku == "CEM-SOL-42").first()
            cot = db.query(Cotizacion).filter(Cotizacion.codigo_cotizacion == codigo).first()
            assert prod.stock_actual == 100
            assert cot.estado == "PENDIENTE_COMPRA"
            assert cot.dni_cliente == "71234567"
            assert cot.nombre_completo_cliente == "Carlos Alberto Reyes"
            assert cot.direccion_entrega == "Av. Pardo 450, Chimbote"
            assert cot.fecha_entrega_solicitada == fecha_entrega
            assert "10 bolsas de cemento sol" in (cot.solicitud_cliente or "")
            assert db.query(Compra).count() == 0

        # Paso 4: Supervisor humano confirma la compra -> recién descuenta stock y registra Compra
        captured = {}

        class DummyResp:
            def raise_for_status(self):
                return None

        class DummyClient:
            def __init__(self, *args, **kwargs):
                pass

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def post(self, url, json=None):
                captured["payload"] = json
                return DummyResp()

        monkeypatch.setattr("app.main.httpx.Client", DummyClient)
        resp_ok = client.post(
            f"/api/v1/cotizaciones/{codigo}/decidir-compra",
            json={
                "accion": "CONFIRMAR",
                "fecha_entrega_confirmada": fecha_entrega,
                "mensaje_personalizado": "Despacho programado por la mañana.",
            },
        )
        assert resp_ok.status_code == 200
        assert resp_ok.json()["status"] == "confirmed"
        assert resp_ok.json()["webhook_dispatched"] is True
        assert "Despacho programado por la mañana." in captured["payload"]["mensaje_html"]

        with TestingSession() as db:
            prod = db.query(Producto).filter(Producto.sku == "CEM-SOL-42").first()
            cot = db.query(Cotizacion).filter(Cotizacion.codigo_cotizacion == codigo).first()
            compra = db.query(Compra).filter(Compra.codigo_cotizacion == codigo).first()
            assert prod.stock_actual == 90
            assert cot.estado == "COMPRADA"
            assert cot.fecha_entrega_solicitada == fecha_entrega
            assert compra is not None
            assert compra.dni_cliente == "71234567"
            assert compra.nombre_completo_cliente == "Carlos Alberto Reyes"
            assert compra.direccion_entrega == "Av. Pardo 450, Chimbote"
            assert compra.fecha_entrega_confirmada == fecha_entrega
            assert float(compra.total) == 295.00
    finally:
        app.dependency_overrides.clear()


def test_aprobar_manual_incluye_mensaje_personalizado_y_no_descuenta_stock(monkeypatch):
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSession = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    Base.metadata.create_all(bind=engine)

    def override_get_db():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    fecha_inicial = _proxima_fecha_habil(dias_adelante=1)
    fecha_actualizada = _proxima_fecha_habil(dias_adelante=2)

    with TestingSession() as db:
        db.add(
            Producto(
                sku="LAD-KIN-18",
                nombre="Ladrillo King Kong 18 Huecos Tipo IV",
                unidad="Millar",
                valor_unitario=650.00,
                stock_actual=45,
                stock_minimo=10,
            )
        )
        db.add(
            Cotizacion(
                codigo_cotizacion="MAR-0612",
                chat_id="999",
                cliente_nombre="María",
                fecha_entrega_solicitada=fecha_inicial,
                items_json=[{"sku": "LAD-KIN-18", "cantidad": 60, "valor_unitario": 650.0, "subtotal_item": 39000.0}],
                subtotal=39000.00,
                igv=7020.00,
                total=46020.00,
                confianza_ia=0.80,
                motivo_revision="Stock insuficiente",
                estado="PENDIENTE_REVISION",
            )
        )
        db.commit()

    captured = {}

    class DummyResp:
        def raise_for_status(self):
            return None

    class DummyClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, url, json=None):
            captured["payload"] = json
            return DummyResp()

    monkeypatch.setattr("app.main.httpx.Client", DummyClient)
    app.dependency_overrides[get_db] = override_get_db
    try:
        client = TestClient(app)
        resp = client.post(
            "/api/v1/cotizaciones/MAR-0612/aprobar",
            json={
                "items": [{"sku": "LAD-KIN-18", "cantidad": 40}],
                "fecha_entrega_solicitada": fecha_actualizada,
                "mensaje_personalizado": "Ajustamos a 40 millares por disponibilidad actual.",
            },
        )
        assert resp.status_code == 200
        assert resp.json()["webhook_dispatched"] is True
        assert "Ajustamos a 40 millares" in captured["payload"]["mensaje_html"]

        with TestingSession() as db:
            prod = db.query(Producto).filter(Producto.sku == "LAD-KIN-18").first()
            cot = db.query(Cotizacion).filter(Cotizacion.codigo_cotizacion == "MAR-0612").first()
            assert prod.stock_actual == 45  # No descuenta hasta que el cliente acepte
            assert cot.estado == "APROBADA_MANUAL"
            assert cot.nota_asesor == "Ajustamos a 40 millares por disponibilidad actual."
    finally:
        app.dependency_overrides.clear()


def test_supervisor_rechaza_compra_notifica_cliente_sin_descontar_stock(monkeypatch):
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSession = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    Base.metadata.create_all(bind=engine)

    def override_get_db():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    with TestingSession() as db:
        db.add(
            Producto(
                sku="CEM-SOL-42",
                nombre="Cemento Portland Tipo I Sol (42.5 kg)",
                unidad="Bolsa",
                valor_unitario=25.00,
                stock_actual=100,
                stock_minimo=20,
            )
        )
        db.add(
            Cotizacion(
                codigo_cotizacion="JUA-0612",
                chat_id="777",
                cliente_nombre="Juan",
                fecha_entrega_solicitada=_proxima_fecha_habil(),
                items_json=[{"sku": "CEM-SOL-42", "cantidad": 20, "valor_unitario": 25.0, "subtotal_item": 500.0}],
                subtotal=500.00,
                igv=90.00,
                total=590.00,
                confianza_ia=0.98,
                solicitud_cliente="20 bolsas de cemento",
                estado="PENDIENTE_COMPRA",
            )
        )
        db.commit()

    enviado = {}

    def fake_send(chat_id: str, mensaje_html: str):
        enviado["chat_id"] = chat_id
        enviado["mensaje_html"] = mensaje_html
        return True, None

    monkeypatch.setattr("app.main._enviar_mensaje_telegram_directo", fake_send)
    app.dependency_overrides[get_db] = override_get_db
    try:
        client = TestClient(app)
        resp = client.post(
            "/api/v1/cotizaciones/JUA-0612/decidir-compra",
            json={
                "accion": "RECHAZAR",
                "mensaje_personalizado": "No contamos con unidad disponible para la zona indicada.",
            },
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "rejected"
        assert data["estado"] == "RECHAZADA"
        assert data["notificado_cliente"] is True
        assert "rechazado" in enviado["mensaje_html"].lower()
        assert "No contamos con unidad disponible" in enviado["mensaje_html"]

        with TestingSession() as db:
            prod = db.query(Producto).filter(Producto.sku == "CEM-SOL-42").first()
            cot = db.query(Cotizacion).filter(Cotizacion.codigo_cotizacion == "JUA-0612").first()
            assert prod.stock_actual == 100
            assert cot.estado == "RECHAZADA"
            assert db.query(Compra).count() == 0
    finally:
        app.dependency_overrides.clear()


def test_multiples_compras_mismo_cliente_no_colisionan(monkeypatch):
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSession = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    Base.metadata.create_all(bind=engine)

    def override_get_db():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    ddmm = ahora_lima().strftime("%d%m")
    codigo_1 = f"CAR-{ddmm}-01"
    fecha_entrega = _proxima_fecha_habil()

    with TestingSession() as db:
        db.add(
            Producto(
                sku="CEM-SOL-42",
                nombre="Cemento Portland Tipo I Sol (42.5 kg)",
                unidad="Bolsa",
                valor_unitario=25.00,
                stock_actual=100,
                stock_minimo=20,
            )
        )
        db.add(
            Cotizacion(
                codigo_cotizacion=codigo_1,
                chat_id="123",
                cliente_nombre="Carlos",
                fecha_entrega_solicitada=fecha_entrega,
                items_json=[{"sku": "CEM-SOL-42", "cantidad": 5, "valor_unitario": 25.0, "subtotal_item": 125.0}],
                subtotal=125.00,
                igv=22.50,
                total=147.50,
                confianza_ia=1.0,
                estado="COMPRADA",
            )
        )
        db.commit()

    app.dependency_overrides[get_db] = override_get_db
    try:
        client = TestClient(app)
        # Segunda cotización el mismo día -> debe generar -02
        monkeypatch.setattr(
            "app.gemini_service.analizar_mensaje",
            lambda **kwargs: AnalisisPedidoIA(
                intencion="COTIZAR",
                cliente_nombre="Carlos",
                fecha_entrega="",
                items=[ItemExtraido(sku="CEM-SOL-42", cantidad=8, producto_mencionado="cemento")],
                confianza=0.98,
                observacion_ambiguedad="",
                respuesta_html_telegram="ok",
            ),
        )
        r_cot = client.post(
            "/api/v1/mensaje",
            json={"chat_id": "123", "cliente_nombre": "Carlos", "texto": "8 cemento"},
        )
        assert r_cot.status_code == 200
        codigo_2 = r_cot.json()["codigo"]
        assert codigo_2.endswith("-02")

        # Aunque Gemini devuelva erróneamente CAR-XXYY-01 del historial cuando el cliente dice "quiero comprarlo",
        # el backend ignora el código no escrito en texto y toma la última cotización vigente (-02).
        monkeypatch.setattr(
            "app.gemini_service.analizar_mensaje",
            lambda **kwargs: AnalisisPedidoIA(
                intencion="ACEPTAR_COT",
                cliente_nombre="Carlos",
                fecha_entrega="",
                codigo_cotizacion=codigo_1,
                items=[],
                confianza=0.99,
                observacion_ambiguedad="",
                respuesta_html_telegram="ok",
            ),
        )
        r_acepta = client.post(
            "/api/v1/mensaje",
            json={"chat_id": "123", "cliente_nombre": "Carlos", "texto": "quiero comprarlo"},
        )
        assert r_acepta.status_code == 200
        assert r_acepta.json()["codigo"] == codigo_2
        assert "DNI" in r_acepta.json()["mensaje_html"]

        # Si el cliente escribe explícitamente el código completo y Gemini lo recorta, Python conserva el completo
        monkeypatch.setattr(
            "app.gemini_service.analizar_mensaje",
            lambda **kwargs: AnalisisPedidoIA(
                intencion="CONSULTAR_CITA_COT",
                cliente_nombre="Carlos",
                fecha_entrega="",
                codigo_cotizacion=f"CAR-{ddmm}",
                items=[],
                confianza=0.99,
                observacion_ambiguedad="",
                respuesta_html_telegram="ok",
            ),
        )
        r_consulta = client.post(
            "/api/v1/mensaje",
            json={"chat_id": "123", "cliente_nombre": "Carlos", "texto": f"estado de {codigo_2}"},
        )
        assert r_consulta.status_code == 200
        assert r_consulta.json()["codigo"] == codigo_2
    finally:
        app.dependency_overrides.clear()
