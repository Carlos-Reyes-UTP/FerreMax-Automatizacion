"""Panel de Control Comercial para FerreMax Distribuciones S.A.C."""

import base64
import hashlib
import json
import os

import pandas as pd
import plotly.express as px
import requests
import streamlit as st

BACKEND_URL = os.getenv("BACKEND_URL", "http://backend:8000").rstrip("/")

st.set_page_config(
    page_title="FerreMax Distribuciones S.A.C. | Control Comercial",
    layout="wide",
)

# Solo resaltamos botones de acción principales para conservar el selector nativo de tema (claro/oscuro)
CUSTOM_CSS = """
<style>
    button[kind="primary"],
    div[data-testid="stFormSubmitButton"] button {
        background-color: #D97706 !important;
        border-color: #D97706 !important;
        color: #FFFFFF !important;
        font-weight: 600 !important;
        border-radius: 6px !important;
    }
    button[kind="primary"]:hover,
    div[data-testid="stFormSubmitButton"] button:hover {
        background-color: #B45309 !important;
        border-color: #B45309 !important;
    }
</style>
"""

ESTADOS_LEGIBLES = {
    "APROBADA_AUTO": "Cotización Emitida",
    "APROBADA_MANUAL": "Aprobada por Asesor",
    "PENDIENTE_REVISION": "Cotización en Revisión",
    "PENDIENTE_COMPRA": "Compra por Supervisar",
    "COMPRADA": "Compra Confirmada",
    "RECHAZADA": "Compra Rechazada",
    "CANCELADA": "Cancelada",
}

PALETA_SOBRIA = {
    "Compra Confirmada": "#1E3A5F",
    "Compra por Supervisar": "#334155",
    "Cotización Emitida": "#475569",
    "Aprobada por Asesor": "#64748B",
    "Cotización en Revisión": "#94A3B8",
    "Compra Rechazada": "#CBD5E1",
    "Cancelada": "#E2E8F0",
}


def fetch_json(endpoint: str) -> list[dict]:
    """Consulta un endpoint GET del servicio comercial."""
    resp = requests.get(f"{BACKEND_URL}{endpoint}", timeout=10)
    resp.raise_for_status()
    return resp.json()


def _huella_datos(cotizaciones: list[dict], compras: list[dict], productos: list[dict]) -> str:
    """Calcula una huella compacta para detectar cambios nuevos sin recargar innecesariamente."""
    resumen = {
        "c": [(x.get("codigo_cotizacion"), x.get("estado"), x.get("total")) for x in cotizaciones],
        "v": [(x.get("id"), x.get("codigo_cotizacion"), x.get("estado")) for x in compras],
        "p": [(x.get("sku"), x.get("stock_actual")) for x in productos],
    }
    raw = json.dumps(resumen, sort_keys=True, default=str).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


@st.fragment(run_every=3)
def vigilar_cambios_en_vivo(habilitado: bool) -> None:
    """Consulta silenciosamente cada 3 segundos y refresca solo cuando llegan cambios."""
    if not habilitado:
        return
    try:
        cots = fetch_json("/api/v1/cotizaciones")
        comps = fetch_json("/api/v1/compras")
        prods = fetch_json("/api/v1/productos")
        nueva_huella = _huella_datos(cots, comps, prods)
        huella_previa = st.session_state.get("huella_datos")
        if huella_previa and nueva_huella != huella_previa:
            st.session_state["huella_datos"] = nueva_huella
            st.rerun(scope="app")
    except Exception:
        pass


def main() -> None:
    st.markdown(CUSTOM_CSS, unsafe_allow_html=True)

    col_title, col_auto, col_action = st.columns([4.2, 1.4, 1.2])
    with col_title:
        st.title("FerreMax Distribuciones S.A.C.")
        st.caption("Panel de Control Comercial, Cotizaciones, Compras e Inventario - Firma Gonzalo TIcs")
    with col_auto:
        st.write("")
        auto_refresh = st.toggle("Actualización automática", value=True)
    with col_action:
        st.write("")
        if st.button("Actualizar Datos", use_container_width=True):
            st.rerun()

    try:
        cotizaciones = fetch_json("/api/v1/cotizaciones")
        compras = fetch_json("/api/v1/compras")
        productos = fetch_json("/api/v1/productos")
    except Exception:
        st.error(
            "No fue posible conectar con el servicio comercial en este momento. "
            "Verifica que el sistema esté activo e intenta nuevamente."
        )
        st.stop()

    st.session_state["huella_datos"] = _huella_datos(cotizaciones, compras, productos)
    vigilar_cambios_en_vivo(auto_refresh)

    df_cot = pd.DataFrame(cotizaciones)
    df_comp = pd.DataFrame(compras)
    df_prod = pd.DataFrame(productos)

    tab_resumen, tab_revision, tab_sup_compras, tab_compras, tab_inv = st.tabs(
        [
            "Resumen Comercial",
            "Revisión de Cotizaciones",
            "Supervisión de Compras",
            "Compras Confirmadas",
            "Inventario",
        ]
    )

    # ------------------------------------------------------------------
    # TAB 1: Resumen Comercial
    # ------------------------------------------------------------------
    with tab_resumen:
        if df_cot.empty:
            total_cotizado = 0.0
            pendientes_cot = 0
            pendientes_compra = 0
        else:
            df_activas = df_cot[~df_cot["estado"].isin(["CANCELADA", "RECHAZADA"])]
            total_cotizado = float(df_activas["total"].sum()) if not df_activas.empty else 0.0
            pendientes_cot = int((df_cot["estado"] == "PENDIENTE_REVISION").sum())
            pendientes_compra = int((df_cot["estado"] == "PENDIENTE_COMPRA").sum())

        total_comprado = (
            float(df_comp["total"].sum()) if not df_comp.empty else 0.0
        )
        stock_bajo = (
            int((df_prod["stock_actual"] <= df_prod["stock_minimo"]).sum())
            if not df_prod.empty
            else 0
        )

        m1, m2, m3, m4, m5 = st.columns(5)
        m1.metric("Monto Cotizado", f"S/. {total_cotizado:,.2f}")
        m2.metric("Ventas Confirmadas", f"S/. {total_comprado:,.2f}")
        m3.metric("Cotizaciones por Revisar", pendientes_cot)
        m4.metric("Compras por Supervisar", pendientes_compra)
        m5.metric("Stock Bajo", stock_bajo)

        st.divider()

        if df_cot.empty:
            st.info("Aún no se han registrado cotizaciones.")
        else:
            df_vista = df_cot.copy()
            df_vista["estado_comercial"] = df_vista["estado"].map(
                lambda e: ESTADOS_LEGIBLES.get(e, e)
            )
            resumen_estados = (
                df_vista.groupby("estado_comercial", as_index=False)
                .agg(cantidad=("codigo_cotizacion", "count"), monto=("total", "sum"))
            )

            c1, c2 = st.columns(2)
            with c1:
                fig_pie = px.pie(
                    resumen_estados,
                    names="estado_comercial",
                    values="cantidad",
                    hole=0.48,
                    title="Distribución de Cotizaciones",
                    color="estado_comercial",
                    color_discrete_map=PALETA_SOBRIA,
                )
                fig_pie.update_layout(legend_title_text="Estado")
                st.plotly_chart(fig_pie, use_container_width=True)

            with c2:
                fig_bar = px.bar(
                    resumen_estados,
                    x="estado_comercial",
                    y="monto",
                    text_auto=".2f",
                    title="Montos por Estado (S/.)",
                    color="estado_comercial",
                    color_discrete_map=PALETA_SOBRIA,
                    labels={"estado_comercial": "Estado", "monto": "Total (S/.)"},
                )
                fig_bar.update_layout(showlegend=False)
                st.plotly_chart(fig_bar, use_container_width=True)

            st.subheader("Historial de Cotizaciones")
            df_tabla = df_vista[
                [
                    "codigo_cotizacion",
                    "cliente_nombre",
                    "fecha_entrega_solicitada",
                    "subtotal",
                    "igv",
                    "total",
                    "estado_comercial",
                ]
            ].rename(
                columns={
                    "codigo_cotizacion": "Código",
                    "cliente_nombre": "Cliente",
                    "fecha_entrega_solicitada": "Fecha de Entrega",
                    "subtotal": "Subtotal (S/.)",
                    "igv": "IGV (S/.)",
                    "total": "Total (S/.)",
                    "estado_comercial": "Estado",
                }
            )
            st.dataframe(df_tabla, use_container_width=True, hide_index=True)

    # ------------------------------------------------------------------
    # TAB 2: Revisión de Pedidos
    # ------------------------------------------------------------------
    with tab_revision:
        st.subheader("Pedidos Pendientes de Revisión")
        if df_cot.empty:
            st.info("No hay cotizaciones registradas.")
        else:
            df_pendientes = df_cot[df_cot["estado"] == "PENDIENTE_REVISION"]
            if df_pendientes.empty:
                st.info("No hay pedidos pendientes de revisión en este momento.")
            else:
                skus_validos = df_prod["sku"].tolist() if not df_prod.empty else []

                for _, row in df_pendientes.iterrows():
                    codigo = row["codigo_cotizacion"]
                    with st.expander(
                        f"{codigo} — Cliente: {row['cliente_nombre']} | "
                        f"Entrega: {row.get('fecha_entrega_solicitada') or 'Sin fecha'} | "
                        f"Total Referencial: S/. {float(row['total']):.2f}",
                        expanded=True,
                    ):
                        st.write(
                            f"**Motivo de revisión:** {row.get('motivo_revision') or 'Validación requerida'}"
                        )

                        items_actuales = row.get("items_json") or []
                        df_items = pd.DataFrame(
                            [
                                {
                                    "sku": it.get("sku", ""),
                                    "producto_mencionado": it.get(
                                        "producto_mencionado", it.get("nombre", "")
                                    ),
                                    "cantidad": max(int(it.get("cantidad", 1)), 1),
                                }
                                for it in items_actuales
                            ]
                        )
                        if df_items.empty:
                            df_items = pd.DataFrame(
                                [
                                    {
                                        "sku": skus_validos[0] if skus_validos else "",
                                        "producto_mencionado": "",
                                        "cantidad": 1,
                                    }
                                ]
                            )

                        editado = st.data_editor(
                            df_items,
                            key=f"editor_{codigo}",
                            num_rows="dynamic",
                            use_container_width=True,
                            column_config={
                                "sku": st.column_config.SelectboxColumn(
                                    "Producto (Código)",
                                    options=skus_validos,
                                    required=True,
                                ),
                                "producto_mencionado": st.column_config.TextColumn(
                                    "Solicitud Original del Cliente",
                                    disabled=True,
                                ),
                                "cantidad": st.column_config.NumberColumn(
                                    "Cantidad",
                                    min_value=1,
                                    step=1,
                                    required=True,
                                ),
                            },
                        )

                        nueva_fecha = st.text_input(
                            "Fecha de entrega (opcional al cotizar, formato DD/MM/AAAA)",
                            value=str(row.get("fecha_entrega_solicitada") or ""),
                            key=f"fecha_{codigo}",
                        )

                        mensaje_personalizado = st.text_area(
                            "Mensaje personalizado para el cliente (opcional)",
                            placeholder=(
                                "Ej. Ajustamos la cantidad de ladrillos a 40 millares según el stock "
                                "disponible en almacén para cumplir con la entrega en la fecha acordada."
                            ),
                            key=f"msg_{codigo}",
                        )

                        if st.button(
                            f"Aprobar y Enviar Cotización ({codigo})",
                            key=f"btn_aprobar_{codigo}",
                            type="primary",
                        ):
                            items_payload = [
                                {"sku": str(r["sku"]), "cantidad": int(r["cantidad"])}
                                for _, r in editado.iterrows()
                                if str(r["sku"]).strip() in skus_validos
                                and int(r["cantidad"]) > 0
                            ]
                            if not items_payload:
                                st.error(
                                    "Debes incluir al menos un producto válido con cantidad mayor a cero."
                                )
                            else:
                                try:
                                    resp = requests.post(
                                        f"{BACKEND_URL}/api/v1/cotizaciones/{codigo}/aprobar",
                                        json={
                                            "items": items_payload,
                                            "fecha_entrega_solicitada": nueva_fecha,
                                            "mensaje_personalizado": mensaje_personalizado,
                                        },
                                        timeout=15,
                                    )
                                    if resp.status_code != 200:
                                        detail = resp.json().get("detail", resp.text)
                                        st.error(f"No se pudo aprobar: {detail}")
                                    else:
                                        data = resp.json()
                                        st.success(
                                            f"Cotización {codigo} aprobada y lista por un total de "
                                            f"S/. {data['total']:.2f}. El stock se descontará cuando "
                                            "el cliente confirme la compra."
                                        )
                                        if data.get("webhook_dispatched"):
                                            st.info(
                                                "La proforma PDF y el mensaje fueron enviados al cliente."
                                            )
                                        else:
                                            st.warning(
                                                "La cotización quedó aprobada, pero el envío automático "
                                                "al chat del cliente no pudo completarse en este momento."
                                            )
                                        if data.get("pdf_base64"):
                                            pdf_bytes = base64.b64decode(data["pdf_base64"])
                                            st.download_button(
                                                label=f"Descargar {data['filename']}",
                                                data=pdf_bytes,
                                                file_name=data["filename"],
                                                mime="application/pdf",
                                                key=f"dl_{codigo}",
                                            )
                                except Exception:
                                    st.error(
                                        "Ocurrió un error al comunicarse con el sistema para aprobar la cotización."
                                    )

    # ------------------------------------------------------------------
    # TAB 3: Supervisión de Compras
    # ------------------------------------------------------------------
    with tab_sup_compras:
        st.subheader("Compras Pendientes de Aprobación")
        if df_cot.empty:
            st.info("No hay solicitudes de compra registradas.")
        else:
            df_pend_compras = df_cot[df_cot["estado"] == "PENDIENTE_COMPRA"]
            if df_pend_compras.empty:
                st.info("No hay compras pendientes de supervisión en este momento.")
            else:
                stock_mapa = (
                    {r["sku"]: int(r["stock_actual"]) for _, r in df_prod.iterrows()}
                    if not df_prod.empty
                    else {}
                )
                for _, row in df_pend_compras.iterrows():
                    codigo = row["codigo_cotizacion"]
                    nombre_mostrar = row.get("nombre_completo_cliente") or row["cliente_nombre"]
                    with st.expander(
                        f"{codigo} — {nombre_mostrar} (DNI: {row.get('dni_cliente') or 'N/A'}) | "
                        f"Entrega: {row.get('fecha_entrega_solicitada') or ''} | "
                        f"Total: S/. {float(row['total']):.2f}",
                        expanded=True,
                    ):
                        col_izq, col_der = st.columns([1, 1.8])
                        with col_izq:
                            st.markdown("**Datos del Cliente para Despacho:**")
                            st.write(f"**DNI:** {row.get('dni_cliente') or '-'}")
                            st.write(f"**Nombre Completo:** {nombre_mostrar}")
                            st.write(f"**Dirección:** {row.get('direccion_entrega') or '-'}")
                            st.write(f"**Fecha de Entrega:** {row.get('fecha_entrega_solicitada') or '-'}")
                            st.markdown("**Lo que pidió el cliente:**")
                            solicitud_txt = row.get("solicitud_cliente") or "Sin registro de texto previo."
                            st.info(solicitud_txt)
                            st.write(f"**Subtotal:** S/. {float(row['subtotal']):.2f}")
                            st.write(f"**IGV (18%):** S/. {float(row['igv']):.2f}")
                            st.write(f"**Total a Confirmar:** S/. {float(row['total']):.2f}")

                        with col_der:
                            st.markdown("**Detalle que se emitirá en la compra:**")
                            items_compra = row.get("items_json") or []
                            df_detalle = pd.DataFrame(
                                [
                                    {
                                        "Código": it.get("sku", ""),
                                        "Producto": it.get("nombre", it.get("producto_mencionado", "")),
                                        "Unidad": it.get("unidad", ""),
                                        "Cantidad": int(it.get("cantidad", 0)),
                                        "V. Unit. (S/.)": f"{float(it.get('valor_unitario', 0.0)):.2f}",
                                        "Subtotal (S/.)": f"{float(it.get('subtotal_item', 0.0)):.2f}",
                                        "Stock Actual": stock_mapa.get(it.get("sku", ""), 0),
                                    }
                                    for it in items_compra
                                ]
                            )
                            st.dataframe(df_detalle, use_container_width=True, hide_index=True)

                        fecha_compra = st.text_input(
                            "Fecha de entrega confirmada (DD/MM/AAAA, lunes a sábado)",
                            value=str(row.get("fecha_entrega_solicitada") or ""),
                            key=f"compra_fecha_{codigo}",
                        )
                        msg_compra = st.text_area(
                            "Mensaje personalizado para el cliente (opcional)",
                            placeholder=(
                                "Indica al cliente cualquier observación de la confirmación o, en caso de "
                                "rechazo, el motivo y cuándo nos comunicaremos con él."
                            ),
                            key=f"compra_msg_{codigo}",
                        )

                        b1, b2, _ = st.columns([1.4, 1.1, 2.5])
                        with b1:
                            if st.button(
                                f"Confirmar Compra ({codigo})",
                                key=f"btn_confirmar_{codigo}",
                                type="primary",
                                use_container_width=True,
                            ):
                                try:
                                    resp = requests.post(
                                        f"{BACKEND_URL}/api/v1/cotizaciones/{codigo}/decidir-compra",
                                        json={
                                            "accion": "CONFIRMAR",
                                            "fecha_entrega_confirmada": fecha_compra,
                                            "mensaje_personalizado": msg_compra,
                                        },
                                        timeout=15,
                                    )
                                    if resp.status_code != 200:
                                        detail = resp.json().get("detail", resp.text)
                                        st.error(f"No se pudo confirmar la compra: {detail}")
                                    else:
                                        data = resp.json()
                                        st.success(
                                            f"Compra {codigo} confirmada por S/. {data['total']:.2f}. "
                                            "Se descontó el stock del inventario."
                                        )
                                        if data.get("webhook_dispatched"):
                                            st.info("Se envió el comprobante PDF de compra al cliente.")
                                        else:
                                            st.warning(
                                                "La compra fue confirmada, pero no se pudo enviar automáticamente "
                                                "el comprobante al chat del cliente en este momento."
                                            )
                                        if data.get("pdf_base64"):
                                            pdf_bytes = base64.b64decode(data["pdf_base64"])
                                            st.download_button(
                                                label=f"Descargar {data['filename']}",
                                                data=pdf_bytes,
                                                file_name=data["filename"],
                                                mime="application/pdf",
                                                key=f"dl_compra_{codigo}",
                                            )
                                except Exception:
                                    st.error("Error de comunicación al confirmar la compra.")

                        with b2:
                            if st.button(
                                f"Rechazar Compra ({codigo})",
                                key=f"btn_rechazar_{codigo}",
                                type="secondary",
                                use_container_width=True,
                            ):
                                try:
                                    resp = requests.post(
                                        f"{BACKEND_URL}/api/v1/cotizaciones/{codigo}/decidir-compra",
                                        json={
                                            "accion": "RECHAZAR",
                                            "mensaje_personalizado": msg_compra,
                                        },
                                        timeout=15,
                                    )
                                    if resp.status_code != 200:
                                        detail = resp.json().get("detail", resp.text)
                                        st.error(f"No se pudo rechazar la compra: {detail}")
                                    else:
                                        data = resp.json()
                                        st.warning(
                                            f"Compra {codigo} rechazada. No se descontó inventario."
                                        )
                                        if data.get("notificado_cliente"):
                                            st.info(
                                                "Se notificó al cliente que el asesor rechazó la compra y se comunicará pronto."
                                            )
                                        else:
                                            st.warning(
                                                "La compra quedó rechazada, pero no se pudo enviar la notificación al chat del cliente."
                                            )
                                except Exception:
                                    st.error("Error de comunicación al rechazar la compra.")

    # ------------------------------------------------------------------
    # TAB 4: Compras Confirmadas
    # ------------------------------------------------------------------
    with tab_compras:
        st.subheader("Registro de Compras Confirmadas")
        if df_comp.empty:
            st.info(
                "Aún no hay compras confirmadas. Cuando un cliente acepte una cotización "
                "enviada, aparecerá aquí y se descontará el inventario."
            )
        else:
            df_comp_vista = df_comp.copy()
            if "nombre_completo_cliente" in df_comp_vista.columns:
                df_comp_vista["cliente_mostrar"] = df_comp_vista["nombre_completo_cliente"].fillna(
                    df_comp_vista["cliente_nombre"]
                )
            else:
                df_comp_vista["cliente_mostrar"] = df_comp_vista["cliente_nombre"]
            for col_opt in ("dni_cliente", "direccion_entrega"):
                if col_opt not in df_comp_vista.columns:
                    df_comp_vista[col_opt] = ""

            df_comp_vista = df_comp_vista[
                [
                    "codigo_cotizacion",
                    "dni_cliente",
                    "cliente_mostrar",
                    "direccion_entrega",
                    "fecha_entrega_confirmada",
                    "subtotal",
                    "igv",
                    "total",
                    "estado",
                    "confirmado_en",
                ]
            ].rename(
                columns={
                    "codigo_cotizacion": "Código Cotización",
                    "dni_cliente": "DNI",
                    "cliente_mostrar": "Nombre Completo",
                    "direccion_entrega": "Dirección",
                    "fecha_entrega_confirmada": "Entrega Confirmada",
                    "subtotal": "Subtotal (S/.)",
                    "igv": "IGV (S/.)",
                    "total": "Total (S/.)",
                    "estado": "Estado",
                    "confirmado_en": "Fecha de Confirmación",
                }
            )
            st.dataframe(df_comp_vista, use_container_width=True, hide_index=True)

    # ------------------------------------------------------------------
    # TAB 4: Inventario
    # ------------------------------------------------------------------
    with tab_inv:
        st.subheader("Catálogo e Inventario Disponible")
        if df_prod.empty:
            st.warning("No hay productos registrados en el inventario.")
        else:
            df_inv = df_prod.copy()
            df_inv["estado_stock"] = df_inv.apply(
                lambda r: "Stock Bajo" if r["stock_actual"] <= r["stock_minimo"] else "Disponible",
                axis=1,
            )

            criticos = df_inv[df_inv["estado_stock"] == "Stock Bajo"]
            if not criticos.empty:
                st.warning(
                    f"Atención: {len(criticos)} producto(s) presentan un nivel igual o menor al stock mínimo."
                )

            df_inv_vista = df_inv.rename(
                columns={
                    "sku": "Código",
                    "nombre": "Producto",
                    "unidad": "Unidad",
                    "valor_unitario": "Valor Unitario (S/.)",
                    "stock_actual": "Stock Actual",
                    "stock_minimo": "Stock Mínimo",
                    "estado_stock": "Estado",
                }
            )

            def resaltar_bajo(row: pd.Series) -> list[str]:
                if row["Estado"] == "Stock Bajo":
                    return ["background-color: #FEF2F2; color: #991B1B; font-weight: 600"] * len(row)
                return [""] * len(row)

            st.dataframe(
                df_inv_vista.style.apply(resaltar_bajo, axis=1),
                use_container_width=True,
                hide_index=True,
            )

            st.divider()
            st.subheader("Actualizar Stock de Producto")
            with st.form("form_reponer_stock"):
                c_sku, c_qty = st.columns(2)
                with c_sku:
                    sku_sel = st.selectbox(
                        "Selecciona un producto",
                        options=df_prod["sku"].tolist(),
                        format_func=lambda s: f"{s} — {df_prod.loc[df_prod['sku'] == s, 'nombre'].values[0]}",
                    )
                stock_actual_sel = int(
                    df_prod.loc[df_prod["sku"] == sku_sel, "stock_actual"].values[0]
                )
                with c_qty:
                    nuevo_stock = st.number_input(
                        "Nuevo Stock Disponible",
                        min_value=0,
                        value=stock_actual_sel,
                        step=10,
                    )
                submitted = st.form_submit_button("Guardar Stock", type="primary")
                if submitted:
                    try:
                        resp = requests.patch(
                            f"{BACKEND_URL}/api/v1/productos/{sku_sel}/stock",
                            json={"stock_actual": int(nuevo_stock)},
                            timeout=10,
                        )
                        resp.raise_for_status()
                        st.success(
                            f"El stock de {sku_sel} se actualizó a {int(nuevo_stock)} unidades."
                        )
                        st.rerun()
                    except Exception:
                        st.error("No se pudo actualizar el inventario en este momento.")


if __name__ == "__main__":
    main()
