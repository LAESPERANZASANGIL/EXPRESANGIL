-- Liquidacion diaria de los contratistas de SERVICIOS.
--
-- Espejo de la tabla que crea `GuiaRepository.initialize()` en SQLite. Es la
-- misma cuenta que `liquidaciones_semanales` (encomiendas entregadas por valor
-- por encomienda, menos descuentos), pero por un solo dia. Un dia pagado aqui
-- no se vuelve a pagar en la liquidacion semanal.
--
-- Fechas como TEXT ISO e importes en BIGINT, igual que en 0001.

CREATE TABLE IF NOT EXISTS liquidaciones_diarias (
    fecha         TEXT NOT NULL,
    empleado      TEXT NOT NULL,
    entregas          BIGINT NOT NULL DEFAULT 0,
    valor_encomienda  BIGINT NOT NULL DEFAULT 0,
    subtotal          BIGINT NOT NULL DEFAULT 0,
    descuento_prestamos BIGINT NOT NULL DEFAULT 0,
    otros_descuentos  BIGINT NOT NULL DEFAULT 0,
    total_pagar       BIGINT NOT NULL DEFAULT 0,
    forma_pago    TEXT NOT NULL DEFAULT '',
    observaciones TEXT NOT NULL DEFAULT '',
    registrada_en TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (fecha, empleado)
);

-- Hay pagos y nombres de personas: sin politicas, solo la conexion directa
-- de la aplicacion la ve (PostgREST con la clave anonima, no).
ALTER TABLE liquidaciones_diarias ENABLE ROW LEVEL SECURITY;
