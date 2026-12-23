-- Fondo de cesantias del empleado y el que tenia al liquidarle el corte anual.
--
-- Espejo de las columnas que agrega `GuiaRepository.initialize()` en SQLite.

ALTER TABLE operadores ADD COLUMN IF NOT EXISTS fondo_cesantias TEXT NOT NULL DEFAULT '';
ALTER TABLE liquidaciones_laborales ADD COLUMN IF NOT EXISTS fondo_cesantias TEXT NOT NULL DEFAULT '';
