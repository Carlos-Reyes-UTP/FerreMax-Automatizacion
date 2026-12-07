# FerreMax Distribuciones S.A.C. — Cotizador Automatizado con IA Generativa, RPA y CI/CD

Solución automatizada *end-to-end* para la interpretación de solicitudes de cotización en lenguaje natural mediante **Google Gemini**, validación de inventario en **PostgreSQL**, generación de proformas PDF con **ReportLab**, orquestación RPA con **n8n + Telegram**, monitoreo *Human-in-the-Loop* en **Streamlit** y pipeline **CI/CD** en **GitHub Actions**.

---

## Arquitectura de Servicios

```text
[Cliente Telegram]
       │  1. Mensaje libre ("20 bolsas cemento sol...")
       ▼
[n8n (Puerto 5678)]
       │  2. HTTP POST /api/v1/mensaje
       ▼
[Backend FastAPI (Puerto 8000)] ◄──► [Google Gemini API (Structured Outputs)]
       │  3. Consulta Stock / Registra Cotización
       ▼
[PostgreSQL 16 (Puerto 5432)]
       │
       ├──► Confianza >= 0.85 y Stock OK:
       │       Genera PDF (ReportLab) ──► n8n envía PDF al Telegram del cliente
       │
       └──► Confianza < 0.85 o Sin Stock:
               Estado = PENDIENTE_REVISION ──► Asesor aprueba en [Dashboard Streamlit (8501)]
               Streamlit dispara Webhook a n8n ──► n8n envía PDF definitivo al cliente
```

---

## Requisitos Previos

1. **Docker** y **Docker Compose** instalados y en ejecución.
2. Archivo `.env` en la raíz del proyecto con las variables:
   * `GEMINI_API_KEY`
   * `GEMINI_MODEL`
   * `POSTGRES_USER`
   * `POSTGRES_PASSWORD`
   * `POSTGRES_DB`
   * `DATABASE_URL`
   * `TELEGRAM_BOT_TOKEN`
   * *(Opcional para túnel público)* `WEBHOOK_URL`

---

## Despliegue Local con Docker Compose

```bash
docker compose up -d --build
docker compose ps
```

Servicios expuestos:
* **Backend FastAPI (Docs Swagger):** `http://localhost:8000/docs`
* **Healthcheck Backend:** `http://localhost:8000/health`
* **Dashboard Ejecutivo Streamlit:** `http://localhost:8501`
* **Orquestador RPA n8n:** `http://localhost:5678`
* **PostgreSQL 16:** `localhost:5432`

---

## Configuración de n8n y Telegram

1. Exponer el puerto `5678` mediante túnel HTTPS (`cloudflared tunnel --url http://localhost:5678` o `ngrok http 5678`).
2. Configurar `WEBHOOK_URL=<URL_HTTPS_DEL_TUNEL>` en `.env` y reiniciar n8n:
   ```bash
   docker compose up -d n8n
   ```
3. Ingresar a `http://localhost:5678`, importar los workflows:
   * `n8n/workflow_telegram_cotizador.json`
   * `n8n/workflow_aprobacion_manual.json`
4. Asociar las credenciales de Telegram con `TELEGRAM_BOT_TOKEN` y activar ambos flujos.

---

## Pruebas Unitarias

```bash
PYTHONPATH=backend pytest -v tests/
```

Incluye cobertura para:
* `tests/test_pricing.py`: Cálculo exacto de IGV (18 %), redondeo a 2 decimales y bloqueo por quiebre de stock / baja confianza.
* `tests/test_gemini_schema.py`: Validación estricta del esquema Pydantic `AnalisisPedidoIA`, normalización y generación de códigos `XXX-DDMM`.
* `tests/test_pdf_generator.py`: Generación válida de proformas PDF con `ReportLab` iniciando con `%PDF-`.
