-- scripts/add_ticket_costo.sql
-- Agrega las columnas 'costo' y 'costo_guardado_en' a la tabla ticket_incidencia.
-- Haz BACKUP de la base de datos antes de ejecutar.

ALTER TABLE ticket_incidencia
  ADD COLUMN costo DECIMAL(10,2) NULL,
  ADD COLUMN costo_guardado_en DATETIME NULL;

-- Nota: si tu base de datos tiene restricciones o un esquema ligeramente distinto,
-- revisa y ajusta el tipo/NULL según corresponda.
