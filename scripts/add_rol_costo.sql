-- scripts/add_rol_costo.sql
-- Añade la columna opcional 'costo' a la tabla 'rol'.
-- Haz backup antes de ejecutar.

ALTER TABLE `rol`
  ADD COLUMN `costo` DECIMAL(10,2) NULL DEFAULT NULL COMMENT 'Costo opcional asociado al rol';
