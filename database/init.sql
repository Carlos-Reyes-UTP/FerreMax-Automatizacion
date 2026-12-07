-- Inicialización de base de datos para FerreMax Distribuciones S.A.C.

CREATE TABLE IF NOT EXISTS productos (
    sku VARCHAR(20) PRIMARY KEY,
    nombre VARCHAR(150) NOT NULL,
    unidad VARCHAR(30) NOT NULL,
    valor_unitario NUMERIC(10, 2) NOT NULL,
    stock_actual INTEGER NOT NULL,
    stock_minimo INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS cotizaciones (
    codigo_cotizacion VARCHAR(15) PRIMARY KEY,
    chat_id VARCHAR(50) NOT NULL,
    cliente_nombre VARCHAR(120) NOT NULL,
    fecha_entrega_solicitada VARCHAR(60),
    items_json JSONB NOT NULL,
    subtotal NUMERIC(10, 2) NOT NULL,
    igv NUMERIC(10, 2) NOT NULL,
    total NUMERIC(10, 2) NOT NULL,
    confianza_ia NUMERIC(4, 2) NOT NULL,
    motivo_revision TEXT,
    nota_asesor TEXT,
    solicitud_cliente TEXT,
    dni_cliente VARCHAR(15),
    nombre_completo_cliente VARCHAR(150),
    direccion_entrega TEXT,
    estado VARCHAR(30) NOT NULL,
    creado_en TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS compras (
    id SERIAL PRIMARY KEY,
    codigo_cotizacion VARCHAR(15) UNIQUE NOT NULL REFERENCES cotizaciones(codigo_cotizacion),
    chat_id VARCHAR(50) NOT NULL,
    cliente_nombre VARCHAR(120) NOT NULL,
    dni_cliente VARCHAR(15),
    nombre_completo_cliente VARCHAR(150),
    direccion_entrega TEXT,
    fecha_entrega_confirmada VARCHAR(30) NOT NULL,
    items_json JSONB NOT NULL,
    subtotal NUMERIC(10, 2) NOT NULL,
    igv NUMERIC(10, 2) NOT NULL,
    total NUMERIC(10, 2) NOT NULL,
    estado VARCHAR(30) NOT NULL DEFAULT 'CONFIRMADA',
    confirmado_en TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS mensajes_chat (
    id SERIAL PRIMARY KEY,
    chat_id VARCHAR(50) NOT NULL,
    rol VARCHAR(20) NOT NULL,
    contenido TEXT NOT NULL,
    creado_en TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

INSERT INTO productos (sku, nombre, unidad, valor_unitario, stock_actual, stock_minimo) VALUES
    ('CEM-SOL-42', 'Cemento Portland Tipo I Sol (42.5 kg)', 'Bolsa', 25.00, 500, 80),
    ('FIE-COR-12', 'Fierro Corrugado ASTM A615 1/2" x 9m', 'Varilla', 32.00, 350, 60),
    ('FIE-COR-38', 'Fierro Corrugado ASTM A615 3/8" x 9m', 'Varilla', 18.50, 400, 70),
    ('LAD-KIN-18', 'Ladrillo King Kong 18 Huecos Tipo IV', 'Millar', 650.00, 45, 10),
    ('PIN-LAT-BL', 'Pintura Látex Lavable Blanco Mate (4L)', 'Galón', 45.00, 120, 25),
    ('TUB-PVC-2', 'Tubo PVC SAP Desagüe 2" x 3m', 'Unidad', 14.00, 200, 40),
    ('ARE-GRU-M3', 'Arena Gruesa Lavada de Cantera', 'm³', 55.00, 90, 15),
    ('PIE-CHA-M3', 'Piedra Chancada de 1/2"', 'm³', 65.00, 85, 15)
ON CONFLICT (sku) DO NOTHING;
