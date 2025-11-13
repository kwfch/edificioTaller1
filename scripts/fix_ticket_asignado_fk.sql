-- scripts/fix_ticket_asignado_fk.sql
-- Sugerencia de migración para corregir la clave foránea de ticket_incidencia.asignado_a
-- Recomendaciones previas:
--  1) Hacer un BACKUP de la base de datos antes de ejecutar cambios en esquemas.
--  2) Ejecutar esto en una ventana de mantenimiento / cuando nadie esté escribiendo tickets.
--  3) Revisar el nombre real de la constraint FK (aquí asumimos 'fk_tk_rol' como en el error). Si difiere, reemplaza por el nombre real.
--  4) Si existen valores en ticket_incidencia.asignado_a que correspondan a ids de rol y no a personal_tecnico, serán puestos a NULL (se pierde esa referencia). Ajusta según tu lógica de negocio.

START TRANSACTION;

-- 1) Poner a NULL valores que NO correspondan a un id_tecnico existente (evita fallo al añadir FK nueva)
UPDATE ticket_incidencia t
LEFT JOIN personal_tecnico p ON t.asignado_a = p.id_tecnico
SET t.asignado_a = NULL
WHERE p.id_tecnico IS NULL;

-- 2) Eliminar la FK existente que apunta a rol (nombre de constraint tomado del error: fk_tk_rol)
ALTER TABLE ticket_incidencia DROP FOREIGN KEY fk_tk_rol;

-- 3) Añadir la FK correcta hacia personal_tecnico
ALTER TABLE ticket_incidencia
  ADD CONSTRAINT fk_tk_personal_tecnico FOREIGN KEY (asignado_a) REFERENCES personal_tecnico (id_tecnico) ON DELETE SET NULL ON UPDATE CASCADE;

COMMIT;

-- Nota: Si el nombre de la constraint actual no es 'fk_tk_rol', primero consulta:
-- SHOW CREATE TABLE ticket_incidencia;  -- para ver el nombre real
-- y reemplaza 'fk_tk_rol' por el nombre correcto en el script anterior.
