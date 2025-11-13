-- Agrega columna id_ticket a la tabla anuncio y FK hacia ticket_incidencia
-- Haz backup antes de ejecutar.

ALTER TABLE anuncio
  ADD COLUMN id_ticket INT NULL;

-- Si quieres añadir la restricción FK (opcional):
ALTER TABLE anuncio
  ADD CONSTRAINT fk_anuncio_ticket FOREIGN KEY (id_ticket) REFERENCES ticket_incidencia(id_ticket);
