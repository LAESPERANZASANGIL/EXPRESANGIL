-- Empleados y contratistas desactivados: no entran al panel ni aparecen para
-- liquidar, pero conservan todo su historial. Espejo de la columna `activo`
-- que `initialize()` agrega en SQLite.
ALTER TABLE operadores ADD COLUMN IF NOT EXISTS activo BIGINT NOT NULL DEFAULT 1;
