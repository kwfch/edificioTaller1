-- scripts/check_ticket_fk.sql
-- Consultas para inspeccionar la definición de la tabla y filas problemáticas
-- 1) Mostrar DDL para confirmar nombre(s) de constraints (mira la FK que referencia rol)
SHOW CREATE TABLE ticket_incidencia\G

-- 2) Listar filas cuyo asignado_a no tiene correspondencia en personal_tecnico
SELECT t.id_ticket, t.asignado_a, p.id_tecnico AS matched_tecnico
FROM ticket_incidencia t
LEFT JOIN personal_tecnico p ON t.asignado_a = p.id_tecnico
WHERE t.asignado_a IS NOT NULL AND p.id_tecnico IS NULL
ORDER BY t.id_ticket;

-- 3) Ver valores distintos de asignado_a que son inválidos (útil para cuantificar)
SELECT DISTINCT t.asignado_a
FROM ticket_incidencia t
LEFT JOIN personal_tecnico p ON t.asignado_a = p.id_tecnico
WHERE t.asignado_a IS NOT NULL AND p.id_tecnico IS NULL
ORDER BY 1;

-- 4) Contar cuántas filas quedarían afectadas
SELECT COUNT(1) AS invalid_count
FROM ticket_incidencia t
LEFT JOIN personal_tecnico p ON t.asignado_a = p.id_tecnico
WHERE t.asignado_a IS NOT NULL AND p.id_tecnico IS NULL;
