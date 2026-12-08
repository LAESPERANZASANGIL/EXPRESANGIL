-- Empleados y contratistas desactivados: no entran al panel ni aparecen para
-- liquidar, pero conservan todo su historial. Espejo de la columna `activo`
-- que `initialize()` agrega en SQLite.
ALTER TABLE operadores ADD COLUMN IF NOT EXISTS activo BIGINT NOT NULL DEFAULT 1;

-- Contratistas de solo registro (p. ej. OFICINA): sus entregas cuentan para
-- estadistica, pero nunca se les paga por ellas.
ALTER TABLE operadores ADD COLUMN IF NOT EXISTS pagable BIGINT NOT NULL DEFAULT 1;
