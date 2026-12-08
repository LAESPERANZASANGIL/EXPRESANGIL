-- Novedades de nomina: incapacidades, permisos no remunerados y suspensiones.
--
-- Espejo de la tabla que crea `GuiaRepository.initialize()` en SQLite. La
-- nomina del mes las lee para proponer los dias: la incapacidad conserva el
-- salario pero no el auxilio de transporte; el permiso no remunerado y la
-- suspension no pagan ni salario ni auxilio.

CREATE TABLE IF NOT EXISTS novedades_nomina (
    id            BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    empleado      TEXT NOT NULL,
    tipo          TEXT NOT NULL,
    fecha_inicio  TEXT NOT NULL,
    fecha_fin     TEXT NOT NULL,
    observaciones TEXT NOT NULL DEFAULT '',
    registrado_por TEXT NOT NULL DEFAULT '',
    registrado_en  TEXT NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_novedades_empleado ON novedades_nomina (empleado);

-- Dias de incapacidad del mes liquidado: se pagan de salario, no de auxilio.
ALTER TABLE nomina ADD COLUMN IF NOT EXISTS dias_incapacidad BIGINT NOT NULL DEFAULT 0;

-- Hay datos de salud de las personas: sin politicas, solo la conexion directa.
ALTER TABLE novedades_nomina ENABLE ROW LEVEL SECURITY;
