# To-do del proyecto


## 2026-12-12 

- [x] mejoras vista jornada AJAX (no need to reload, reload warning)
- [x] año mes al menos en vista jornada
- [ ] ingreso jornada poder ordenar por columna (al menos nombre, fecha de nacimiento)
- [ ] poder ocultar titulos del reporte de medicion # reconsiderar, era originalmene por MUAC, pero quiza no es tan prioridad
- [x] vista metrica ordenar por fecha descendente y link a ninio
- [ ] poder unir jornadas
- [ ] bug: [2026-12-12 17:11:29] [WARNING] [anthrocalc.person_utils:194] Error calculating WAZ: "t" value 3000-4000 outside of range. Range is birth to 10 years.
[2026-12-12 17:11:29] [INFO] [anthrocalc.person_utils:127] WHZ skipped: height 137.5 cm outside WHO tables (45–120 cm)
- [x] mejoras a vista editar o crear: agregar el campo observaciones, cambiar titulo de visita al nombre de nino - fecha


## 2026-11-02

- [x] Anio y meses cuando es mas de 12 meses.
- [x] Ordenar por edad en lista jornada. Nueva mejora, en jornada input
- [ ] Corregir lo del WAZ HAZ BMI para edades


## 2026-10-04
- [x] Al crear un nuevo niño, redirigir automáticamente a la página del niño.
- [x] En la vista de detalle de visita, permitir agregar la visita a una jornada existente.
- [x] En la vista de jornada, agregar un enlace tipo pop-up para incluir a un niño en la lista de la jornada.
- [x] Añadir botón para guardar la medición por niño en la vista de jornada.
  - Después de guardar, mostrar el estado nutricional en la misma vista que en comunidad.
  - Mostrar una marca de confirmación cuando la medición se haya guardado correctamente.
  - Al guardar la jornada, asociar cada medición con la jornada correspondiente y conservar el resto de valores ingresados.
- [x] Mejorar el feedback visual de la vista individual del paciente.

### Prioridad media
- [x] Agregar un campo opcional para la fecha de ingreso al programa de cada paciente.
- [x] Permitir ordenar la vista de comunidad por nombre o por fecha de nacimiento.
- [x] Corregir el script de decodificación para que también procese el nombre de la familia y el de la madre.

## Notas
- Revisar si algunas tareas requieren validación de UX antes de implementarlas.
- Confirmar el flujo de guardado de jornadas y mediciones para evitar inconsistencias de datos.


