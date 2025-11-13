-- scripts/migrate_asignado_conservative.sql
-- Migración conservadora para evitar pérdida accidental de datos.
-- Objetivo: crear una nueva columna `asignado_tecnico_id`, copiar sólo los valores que efectivamente coincidan con personal_tecnico.id_tecnico,
-- y añadir la FK sobre la nueva columna. No se toca la columna original `asignado_a` hasta que verifiques todo.

-- 1) Crear la nueva columna (NULL por defecto)
ALTER TABLE ticket_incidencia
  ADD COLUMN asignado_tecnico_id INT NULL;

-- 2) Copiar valores válidos (aquellos que ya son id_tecnico existentes)
UPDATE ticket_incidencia t
JOIN personal_tecnico p ON t.asignado_a = p.id_tecnico
SET t.asignado_tecnico_id = p.id_tecnico
WHERE t.asignado_a IS NOT NULL;

-- 3) (Opcional) Verificar cuántas filas quedaron sin migrar
SELECT COUNT(1) AS migrated_count FROM ticket_incidencia WHERE asignado_tecnico_id IS NOT NULL;
SELECT COUNT(1) AS not_migrated_count FROM ticket_incidencia WHERE asignado_a IS NOT NULL AND asignado_tecnico_id IS NULL;

-- 4) Añadir FK sobre la nueva columna (si quieres forzar integridad en la nueva columna)
ALTER TABLE ticket_incidencia
  ADD CONSTRAINT fk_tk_personal_tecnico_new FOREIGN KEY (asignado_tecnico_id) REFERENCES personal_tecnico(id_tecnico) ON DELETE SET NULL ON UPDATE CASCADE;

-- 5) Una vez verificado y con backup, puedes cambiar tu aplicación para usar `asignado_tecnico_id` en vez de `asignado_a`.
-- Luego, si todo está OK, podrías eliminar la FK antigua y renombrar columnas:
-- ALTER TABLE ticket_incidencia DROP FOREIGN KEY fk_tk_rol; -- (si existe)
-- ALTER TABLE ticket_incidencia DROP COLUMN asignado_a;
-- ALTER TABLE ticket_incidencia CHANGE asignado_tecnico_id asignado_a INT NULL;
-- ALTER TABLE ticket_incidencia ADD CONSTRAINT fk_tk_personal_tecnico FOREIGN KEY (asignado_a) REFERENCES personal_tecnico(id_tecnico) ON DELETE SET NULL ON UPDATE CASCADE;

-- NOTA: antes de realizar DROP/CHANGE confirma con SHOW CREATE TABLE y backups.
