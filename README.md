# FerreMax Distribuciones S.A.C. — Solución Automatizada de Cotización y Gestión Comercial (IA + RPA + CI/CD)

Solución automatizada *end-to-end* para interpretar solicitudes de cotización en lenguaje natural mediante **Google Gemini**, validar inventario en **PostgreSQL**, emitir proformas PDF con **ReportLab**, orquestar mensajería en **Telegram + n8n**, supervisar cotizaciones y compras desde un **Panel Comercial en Streamlit** y desplegar automáticamente mediante **Docker + GitHub Actions**.

---

## Arquitectura y Flujo Operativo

```text
[Cliente Telegram]
       │  1. Solicitud de cotización ("quiero 10 bolsas de cemento sol")
       ▼
[n8n (Puerto 5678)]
       │  2. HTTP POST /api/v1/mensaje
       ▼
[Backend FastAPI (Puerto 8000)] ◄──► [Google Gemini API (Structured Outputs)]
       │  3. Consulta Stock / Registra Cotización (XXX-DDMM-NN)
       ▼
[PostgreSQL 16 (Puerto 5432)]
       │
       ├──► Confianza >= 0.85 y Stock OK:
       │       Envía Proforma PDF (ReportLab) ──► Pregunta si desea aceptar la compra
       │
       └──► Confianza < 0.85 o Sin Stock:
               Estado = PENDIENTE_REVISION ──► Asesor ajusta en [Dashboard Streamlit (8501)]
               (puede enviar mensaje personalizado) ──► Envía PDF definitivo al cliente

[Aceptación y Supervisión Obligatoria de Compra]
       │  4. Cliente acepta la compra y entrega en orden:
       │     1) DNI (8 dígitos)  2) Nombre Completo  3) Dirección  4) Fecha de Entrega (Lun-Sáb)
       ▼
  Estado = PENDIENTE_COMPRA (aún sin descontar stock)
       │
       ├──► Supervisor CONFIRMA en [Supervisión de Compras]:
       │       Descuenta stock, registra en tabla `compras` y envía Comprobante PDF vía n8n
       │
       └──► Supervisor RECHAZA (con mensaje personalizado):
               Estado = RECHAZADA (sin descontar stock) y notifica al cliente por Telegram
```

---

## Requisitos Previos

1. **Docker Desktop** instalado y en ejecución.
2. **Archivo `.env`** en la raíz del proyecto (crear copiando `.env.example`):
   ```powershell
   Copy-Item .env.example .env
   ```
   Variables requeridas:
   * `GEMINI_API_KEY`
   * `GEMINI_MODEL` (`gemini-3.5-flash-lite`)
   * `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB`, `DATABASE_URL`
   * `TELEGRAM_BOT_TOKEN`
   * `WEBHOOK_URL` (URL HTTPS pública hacia el puerto `5678`, ej. Tailscale Funnel, `cloudflared` o `ngrok`)

---

## Despliegue Local con Docker Compose

```bash
docker compose up -d --build
docker compose ps
```

Servicios disponibles:
* **Panel de Control Comercial (Streamlit):** `http://localhost:8501`
  * *Resumen Comercial*, *Revisión de Cotizaciones*, *Supervisión de Compras*, *Compras Confirmadas* e *Inventario* (con actualización automática cada 3 segundos y soporte de tema claro/oscuro).
* **Backend FastAPI (Swagger):** `http://localhost:8000/docs`
* **Healthcheck Backend:** `http://localhost:8000/health`
* **Orquestador RPA n8n:** `http://localhost:5678`
* **PostgreSQL 16:** `localhost:5432`

---

## Configuración de n8n y Túnel HTTPS (Tailscale Funnel / Cloudflare / ngrok)

1. Exponer el puerto `5678` por HTTPS (ejemplo con Tailscale Funnel):
   ```powershell
   tailscale funnel --bg 5678
   ```
   *(También puedes usar `cloudflared tunnel --url http://localhost:5678` o `ngrok http 5678`).*
2. Configurar esa URL HTTPS en la variable `WEBHOOK_URL` dentro de `.env` y reiniciar `n8n`:
   ```bash
   docker compose up -d n8n
   ```
3. Ingresar a `http://localhost:5678`, crear tu usuario administrador e importar ambos workflows:
   * `n8n/workflow_telegram_cotizador.json`
   * `n8n/workflow_aprobacion_manual.json`
4. Crear la credencial de **Telegram API** usando `TELEGRAM_BOT_TOKEN`, asignarla a los nodos de Telegram y activar (**Publish**) ambos workflows.

---

## Pruebas Unitarias (`pytest`)

```bash
pytest -v tests/
```

Incluye **26 pruebas unitarias** cubriendo:
* `tests/test_pricing.py`: Cálculo exacto de IGV (18 %), redondeo a 2 decimales, bloqueo por quiebre de stock / baja confianza, recolección progresiva en orden (`DNI → Nombre Completo → Dirección → Fecha de Entrega`), supervisión obligatoria (confirmación y rechazo) y múltiples compras del mismo cliente sin colisiones.
* `tests/test_gemini_schema.py`: Validación del esquema `AnalisisPedidoIA`, normalización y generación de códigos `XXX-DDMM-NN`, validación de DNI de 8 dígitos y fechas de lunes a sábado.
* `tests/test_pdf_generator.py`: Generación válida de proformas PDF con `ReportLab` iniciando con `%PDF-`.

---

## Pipeline CI/CD (GitHub Actions)

Definido en `.github/workflows/ci-cd.yml`, se ejecuta automáticamente en cada `push` y `pull_request` hacia `main`:

1. **`test-and-lint` (`ubuntu-latest`):** Instala dependencias de `backend/requirements.txt` y ejecuta `pytest -v tests/`.
2. **`docker-build-and-verify` (`ubuntu-latest`):** Verifica que las imágenes Docker de `backend` y `dashboard` compilan sin errores con `docker compose build`.
3. **`continuous-deployment` (`self-hosted` en Windows):** Genera `.env` desde los **GitHub Secrets**, reconstruye y levanta los contenedores actualizados (`docker compose up -d --build --remove-orphans`) y verifica `http://localhost:8000/health`.

### Secrets requeridos en GitHub (`Settings → Secrets and variables → Actions`)
* `GEMINI_API_KEY`
* `POSTGRES_USER`
* `POSTGRES_PASSWORD`
* `POSTGRES_DB`
* `DATABASE_URL`
* `TELEGRAM_BOT_TOKEN`
* `WEBHOOK_URL`
*(Opcional)* `GEMINI_MODEL` (por defecto usa `gemini-3.5-flash-lite`).
