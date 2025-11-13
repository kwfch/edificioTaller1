Qué hace este script

El archivo `fix_ticket_asignado_fk.sql` contiene pasos sugeridos para corregir una inconsistencia entre el esquema de la base de datos y el modelo de la aplicación:

- Problema detectado: la columna `ticket_incidencia.asignado_a` en la base de datos tiene una FK que referencia `rol.id_rol` (constraint registrada como `fk_tk_rol` en el error). Sin embargo, el modelo de la aplicación (`app/models.py`) define `asignado_a` como FK a `personal_tecnico.id_tecnico`.

- Riesgo: si la FK apunta a la tabla `rol`, cuando la aplicación intenta guardar un `id_tecnico` (id de `personal_tecnico`) se produce IntegrityError.

Instrucciones rápidas

1) Haz un respaldo de la base de datos (dump) antes de ejecutar cualquier cambio.
2) Revisa el nombre actual de la constraint si no es `fk_tk_rol`:
   - Conéctate a MySQL y ejecuta:
     SHOW CREATE TABLE ticket_incidencia;
   - Busca el nombre de la constraint FK que referencia la tabla `rol`.
3) Ejecuta `scripts/fix_ticket_asignado_fk.sql` en tu servidor MySQL (por ejemplo desde MySQL Workbench o la CLI):
   - mysql -u usuario -p nombre_base_datos < scripts/fix_ticket_asignado_fk.sql

Qué hace el script

- Nulifica los valores de `asignado_a` que no coincidan con `personal_tecnico.id_tecnico`.
- Elimina la FK que apunta a `rol`.
- Crea una nueva FK `fk_tk_personal_tecnico` apuntando a `personal_tecnico(id_tecnico)` con ON DELETE SET NULL.

Notas y consideraciones

- Si deseas conservar el contenido actual de `asignado_a` (por ejemplo porque hoy almacena ids de rol que quieras migrar a técnicos), primero analiza los datos y realiza una migración personalizada antes de poner a NULL.
- Después de aplicar el script, prueba asignar técnicos desde la interfaz para verificar que ya no ocurre IntegrityError.
- Si tu entorno usa réplicas o tiene triggers, revisa impacto adicional.

Si quieres, puedo:
- Generar un script alternativo que cree una nueva columna `asignado_tecnico_id` y migre datos con más cuidado.
- Sugerir comandos para comprobar el estado actual (por ejemplo queries para listar valores inválidos en `ticket_incidencia.asignado_a`).
