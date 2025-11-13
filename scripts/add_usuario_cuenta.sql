-- scripts/add_usuario_cuenta.sql
-- Añade columnas para número de cuenta y tipo de cuenta en la tabla `usuario`.
-- Haz backup antes y aplica en tu entorno de MySQL.

ALTER TABLE `usuario`
  ADD COLUMN `numero_cuenta` VARCHAR(64) NULL,
  ADD COLUMN `tipo_cuenta` VARCHAR(30) NULL;

-- Si prefieres usar un ENUM concreto (MySQL), podrías usar:
-- ALTER TABLE `usuario` ADD COLUMN `tipo_cuenta` ENUM('corriente','caja_ahorros') NULL;

COMMIT;
