-- Novedades que un repartidor reporta sobre cualquier guia del sistema.
--
-- Espejo de la tabla que crea `GuiaRepository.initialize()` en SQLite. Es un
-- registro aparte: no cambia el operador, el estado ni la fecha de gestion de
-- la guia, asi que el informe de salida y el cierre del dia no cambian. Sirve
-- para dejar constancia de quien gestiono una guia (p. ej. de bodega) y que
-- novedad reporto.

CREATE TABLE IF NOT EXISTS novedades_guias (
    id                BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    guia              TEXT NOT NULL,
    novedad           TEXT NOT NULL,
    causal            TEXT NOT NULL DEFAULT '',
    observacion       TEXT NOT NULL DEFAULT '',
    operador          TEXT NOT NULL,
    usuario           TEXT NOT NULL DEFAULT '',
    fecha_trabajo     TEXT NOT NULL,
    operador_asignado TEXT NOT NULL DEFAULT '',
    estado_guia       TEXT NOT NULL DEFAULT '',
    registrada_en     TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_novedades_guias_guia ON novedades_guias (guia);
CREATE INDEX IF NOT EXISTS idx_novedades_guias_fecha ON novedades_guias (fecha_trabajo);

ALTER TABLE novedades_guias ENABLE ROW LEVEL SECURITY;
