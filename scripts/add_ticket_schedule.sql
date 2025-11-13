-- Añade columnas scheduled_fecha (DATE) y scheduled_hora (TIME) a ticket_incidencia
-- Haz backup antes de ejecutar.

ALTER TABLE ticket_incidencia
  ADD COLUMN scheduled_fecha DATE NULL,
  ADD COLUMN scheduled_hora TIME NULL;

-- Después de ejecutar, revisa la app y reiníciala para que el modelo acople.

-- Opcional: si quieres rellenar desde una columna datetime existente, adapta la query:
-- UPDATE ticket_incidencia SET scheduled_fecha = DATE(some_datetime_col), scheduled_hora = TIME(some_datetime_col) WHERE some_datetime_col IS NOT NULL;
