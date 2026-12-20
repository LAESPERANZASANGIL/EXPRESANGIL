-- Ruta de reparto en el mapa (rutas.py): donde queda cada direccion y el
-- trazo de cada via, para no volver a consultar el mapa por lo ya sabido.
--
-- Espejo de las tablas que crea `GuiaRepository.initialize()` en SQLite.
-- `exactitud` dice de donde salio el punto: manual (lo puso el repartidor),
-- entrega (donde estaba el celular al entregar), google, cruce (cruce de las
-- dos vias de la direccion), aproximada o sin_ubicar.

CREATE TABLE IF NOT EXISTS geocodificacion (
    clave          TEXT PRIMARY KEY,
    direccion      TEXT NOT NULL DEFAULT '',
    municipio      TEXT NOT NULL DEFAULT '',
    lat            DOUBLE PRECISION,
    lon            DOUBLE PRECISION,
    exactitud      TEXT NOT NULL DEFAULT '',
    actualizada_en TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS geocodificacion_vias (
    clave          TEXT PRIMARY KEY,
    trazos         TEXT NOT NULL DEFAULT '[]',
    actualizada_en TEXT NOT NULL DEFAULT ''
);

ALTER TABLE geocodificacion ENABLE ROW LEVEL SECURITY;
ALTER TABLE geocodificacion_vias ENABLE ROW LEVEL SECURITY;
