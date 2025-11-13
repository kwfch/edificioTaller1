Migración conservadora para `ticket_incidencia.asignado_a`

Propósito

Si prefieres no ejecutar un ALTER que sustituya la FK actual (que apunta a `rol`) inmediatamente, este enfoque crea una columna nueva `asignado_tecnico_id`, copia solo los valores que ya coinciden con `personal_tecnico.id_tecnico` y ancla la integridad en la nueva columna. De este modo puedes verificar los datos antes de truncar o renombrar columnas.

Pasos recomendados

1) BACKUP completo de la base de datos.
2) Ejecutar `scripts/check_ticket_fk.sql` y revisar:
   - El DDL de `ticket_incidencia` (para confirmar nombres de constraints actuales).
   - Las filas que tienen `asignado_a` inválido (no mapean a `personal_tecnico`).
3) Ejecutar `scripts/migrate_asignado_conservative.sql` (o copiar y pegar las secciones relevantes en MySQL Workbench)
   - Esto crea `asignado_tecnico_id`, migra valores válidos y añade una FK nueva `fk_tk_personal_tecnico_new`.
4) Verificar en la aplicación cambiando temporalmente el modelo/consulta para leer `asignado_tecnico_id` (o ejecutar consultas SQL para comprobar integridad):
   - SELECT * FROM ticket_incidencia WHERE asignado_tecnico_id IS NOT NULL LIMIT 10;
5) Revisar filas no migradas:
   - SELECT * FROM ticket_incidencia WHERE asignado_a IS NOT NULL AND asignado_tecnico_id IS NULL;
   - Analiza si esos valores deben mapearse a técnicos concretos (migración manual) o si representan datos antiguos (IDs de roles) que conviene limpiar.
6) Cuando confirmes que todo está correcto, y tras un backup adicional, decides entre:
   - A) Eliminar la columna antigua `asignado_a` y renombrar `asignado_tecnico_id` → `asignado_a`, o
   - B) Mantener ambas columnas y actualizar la capa de aplicación para usar `asignado_tecnico_id` (requiere cambios en modelos y rutas).

Notas técnicas

- Si la constraint actual no se llama `fk_tk_rol`, revisa `SHOW CREATE TABLE ticket_incidencia` y usa el nombre real en las instrucciones si quieres eliminarla.
- Este método minimiza riesgo: no elimina datos hasta que tú lo confirmes.

Puedo ayudarte con cualquiera de los pasos:
- Generar el ALTER directo (script que borra la FK vieja y crea la nueva). (ya existe `scripts/fix_ticket_asignado_fk.sql` si quieres la opción agresiva)
- Adaptar el código Python para usar la nueva columna (`asignado_tecnico_id`) y ejecutar pruebas rápidas.
- Generar queries para mapear manualmente valores conflictivos antes de migrar.
