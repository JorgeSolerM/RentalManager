# Cierre de las correcciones críticas C-01 y C-02

Base: `c96b035466722e0677399c8971e9383b9ed6e73b`. Revisión económica: `6cd3e580fa45`.
No hay migración ni transformación de datos. El piloto económico no está autorizado.

Se conserva la numeración del informe original: C-01 corresponde al redondeo y C-02 al plan obsoleto (algunas solicitudes describían los problemas en el orden inverso).

## C-02: contabilización de un plan obsoleto

La ruta antigua contabilizaba borradores sin contrastarlos con el plan vigente. Una estancia inicialmente de dos meses generaba 1.200 €; al reducirla a un mes, podía contabilizarse ese importe aunque correspondían 600 €.

`FinancialService.checked_plan` reutiliza la proyección vigente y contrasta los campos económicos, versión, dirección, estado y clave de generación. La utilizan la generación, regeneración, contabilización antigua, contabilización individual y `CollectionPlanService`, dentro del bloqueo transaccional existente. La regeneración elimina exclusivamente borradores. Los cargos contabilizados no se reescriben; una discrepancia histórica exige revisión explícita.

## C-01: céntimos de devoluciones compartidas

Un gasto de 101,01 € se distribuía en 50,51/50,50 €. Tres devoluciones de 33,67 € repartidas independientemente producían 50,52/50,49 €, dejando saldos de -0,01/+0,01 €.

El reparto usa céntimos enteros y restos mayores sobre los importes originales todavía pendientes por propietario. El orden histórico de pagos y el identificador de propietario resuelven empates de forma determinista. Se reutiliza la distribución congelada, incluso cuando cambia después la propiedad. Las tres devoluciones quedan en 16,84/16,83; 16,84/16,83; 16,83/16,84 €, con saldo final 0,00 € por propietario. Las distribuciones históricas incompatibles bloquean el cierre; no se amplía la tolerancia ni se reescribe el historial.

## Alcance y comprobación

Archivos productivos: `financial_service.py`, `collection_plan_service.py`, `owner_settlement_service.py` y `settlement_money.py`, todos en `backend/services/`.
Prueba añadida: `tests/integration/api/test_economic_critical_regressions.py` (18 casos).

Cubre reproducción HTTP 1.200/600 €, regeneración, rutas alternativas, alteraciones del mismo identificador, conservación de cargos contabilizados, devoluciones sucesivas, reparto histórico, bloqueo de cierre inconsistente, concurrencia, reintento e integridad transaccional.

La preparación del candidato registró 583 pruebas únicas superadas dentro de la selección económica, HTTP y seguridad. La verificación posterior al despliegue registró 117 económicas y 76 de seguridad superadas. Estos resultados no equivalen a una batería global sin fallos ni a validación funcional manual.

El despliegue anterior verificó integridad SQLite, claves foráneas, conservación de filas y campos de negocio, esquema y triggers, con revisión `6cd3e580fa45`. Las tablas económicas afectadas estaban vacías en la comprobación de solo lectura. Los cambios observados en contadores y fechas de sincronización correspondían a actividad operativa; no se restauró una copia antigua.

Regresión final del cierre (29/11/2026): **193 pruebas superadas**, sin fallos, errores ni omisiones en la selección: 43 de rutas/plan/inicio económico, 74 de liquidaciones/gastos/devoluciones y 76 de seguridad CSRF/JWT. Una ejecución amplia inicial se interrumpió voluntariamente para delimitar el cierre a estas regresiones; no se contabiliza como resultado completo ni sustituye los fallos abiertos de la auditoría global. No se modificaron expectativas.

El cierre Git verifica los SHA256 de los cuatro archivos instalados contra el manifiesto aprobado y ejecuta de nuevo regresiones sobre copias aisladas del código instalado, sin operaciones de prueba productivas. No cambia servicios, configuración ni datos. Los cambios de reutilización de inquilinos y `output/` quedan excluidos.

## Seguimiento abierto

| ID | Gravedad | Estado pendiente |
|---|---|---|
| A-01 | Alta | Protección SQL insuficiente de históricos del ledger inicial; esta corrección no incorpora inmutabilidad SQL. |
| A-02 | Alta | Recorridos administrativos incompletos de cargos extraordinarios y devolución ordinaria de fianzas. |
| M-01 | Media | Alta de gastos sin identidad idempotente; el pago ya dispone de protección propia. |
| M-02 | Media | Pruebas Alembic con destino ambiguo, fixtures parciales y referencias de revisión antiguas. |
| M-03 | Media | Cambio de renta multiversión fuera del recorrido operativo actual. |
| M-04 | Media | Consultas repetidas y lecturas globales en proyecciones económicas. |
| M-05 | Media | Conciliación bancaria automatizada no implementada; NetFincas no la sustituye. |
| M-06 | Media | Contratos de pruebas desactualizados y fechas JWT dependientes de la duración de la batería. |
| B-01 | Baja | Expectativa literal Cache-Control `no-store` frente a `private, no-store`; tres casos conocidos de inquilinos y otro caso NetFincas en la auditoría general. Sin pérdida de privacidad acreditada; no se cambian expectativas. |
| B-02 | Baja | Filas de cobros demasiado altas en móvil. |

Ninguna de estas diez incidencias se considera resuelta indirectamente. Se mantiene además la observación de un 503 transitorio de `/_ops/ready` durante la comprobación del despliegue: las páginas normales respondían 200, la repetición completa y cinco sondeos posteriores respondieron 200. **La causa no está demostrada**. Conservar seguimiento y correlacionar evidencias si reaparece; no atribuirlo automáticamente a SQLite, carga o arranque.

## Reversión

El respaldo local del despliegue conserva los cuatro archivos anteriores y una copia consistente de SQLite. Su ubicación y los informes completos permanecen en el expediente operativo privado `data/runtime/critical-deploy-20261129/`; no se publican bases, credenciales ni configuraciones privadas.

No es necesario revertir esquema. Una reversión de código reintroduciría ambos defectos y requiere bloquear previamente las operaciones afectadas y autorización operativa. No restaurar automáticamente una base antigua: podría eliminar operaciones legítimas posteriores. Los históricos inconsistentes requieren revisión y corrección trazable, nunca redistribución automática. Este cierre no ejecuta reversión ni reinicio.


## Candidato A-01, A-02 y M-01 — 29/11/2026, sin despliegue

La implementación siguiente existe exclusivamente en el candidato aislado. No modifica el cierre productivo de C-01/C-02 ni autoriza el piloto. Los otros siete asuntos M-02 a M-06, B-01 y B-02 siguen abiertos. El 503 transitorio conserva causa no demostrada.

### A-01: histórico SQL

La revisión dirigida `7de4f691ab56`, hija exclusiva de `6cd3e580fa45`, añade 65 triggers. Conserva los 107 anteriores salvo `corrected_payment_immutable`, sustituido por la transición ligada a su auditoría: el esquema migrado queda en 171 triggers. Protege cargos contabilizados, cobros, asignaciones, gastos, pagos de gastos, configuración económica utilizada, custodia consumida, referencias bancarias e inserciones tardías de líneas en documentos cerrados. Conserva las protecciones ya existentes de pagos al propietario, devoluciones, recuperaciones, compensaciones, regularizaciones y registros de auditoría.

Las correcciones de cobros/gastos y las asignaciones insertan primero una decisión con el estado anterior y posterior exactos. Los triggers realizan su transición en la misma sentencia; no existe un interruptor global para saltar defensas. El cierre de liquidaciones y la emisión de documentos insertan sus líneas antes de fijar el estado cerrado. No cambia el circuito fiscal, sus reglas ni su rama de migraciones.

Las pruebas anteriores que preparaban escenarios alterando directamente movimientos contabilizados ahora crean el estado inicial correcto antes de contabilizar, o verifican el rechazo SQL cuando esa alteración es precisamente lo prohibido. Se conservan los resultados monetarios y no se ajustan las expectativas de los fallos preexistentes.

Las pruebas de creación por metadata instalan el SQL de esta misma revisión mediante `tests/economic_schema.py`: se evita duplicar SQL productivo. En producción los triggers solo se instalan mediante migración autorizada, nunca al arrancar la aplicación.

### A-02: cargos extraordinarios y fianzas

Cuenta económica permite introducir concepto, importe, fecha, motivo y justificación; revisar, confirmar y consultar el historial del cargo extraordinario. Reutiliza BookingCharge, FinancialService y el circuito ordinario de cobros/asignaciones. El cargo no crea un cobro.

Una única tabla estrecha, `booking_economic_operations`, registra decisiones inmutables y sus vínculos a cargos, asignaciones y pagos existentes. Es necesaria porque autorización, retención y aplicación no son movimientos bancarios y no caben correctamente como Payment. No se crean otra tesorería ni otra tabla de saldos.

La constitución de la fianza se calcula a partir de las asignaciones originales, descontando devoluciones bancarias. La devolución voluntaria y la aplicación se muestran separadamente: no vuelven a exigir el cargo original. Pendiente de constituir = máximo(0, exigida − constituida); en custodia = constituida − devuelta voluntariamente − aplicada; pendiente de devolver = custodia − retención pendiente (incluye autorizaciones pendientes); disponible = custodia − autorización pendiente − retención pendiente. Una retención aplicada a una obligación reduce también la retención, sin nuevo cobro.

Ejemplo independiente: fianza exigida/constituida 300 €, devolución voluntaria 100 € → pendiente de constituir 0 €, custodia 200 €, devuelto 100 €. Si solo estaban constituidos 200 €, devolver 100 € deja el pendiente original en 100 €, no 200 €. Retener 80 €, aplicarlos a un cargo de 80 € y devolver 220 € deja caja neta y cargo satisfecho en 80 €, sin saldo disponible ni deuda ficticia.

Autorizar no mueve dinero. Registrar la devolución exige una autorización pendiente y confirmación de que el titular de la custodia ha efectuado la entrega real; RentalManager no ordena transferencias. Retener exige motivo y referencia documental. Cancelar autorización y liberar retención son decisiones adicionales, nunca borrados. Los límites se comprueban bajo BEGIN IMMEDIATE y de nuevo en SQL.

La aplicación conserva la fecha del cobro original para la próxima liquidación elegible, como las asignaciones existentes. No cambia liquidaciones cerradas ni mueve su fecha retrospectivamente. Las fianzas ya consumidas en una liquidación se bloquean y requieren revisión independiente. Las devoluciones bancarias de fianzas con reservas activas exigen cancelar/liberar estas decisiones; una devolución bancaria real sí puede volver a dejar pendiente su constitución. No se confunde con una devolución voluntaria al terminar el alquiler.

La custodia debe ser única e íntegra. No se automatizan custodias divididas, modificaciones de decisiones ya consumidas, conciliación bancaria ni cambios de renta multiversión. Los documentos justificativos se referencian como texto, sin nuevo gestor de adjuntos.

### M-01: intención de alta de gasto

Expense incorpora únicamente `request_key` y `fingerprint`. El formulario genera un UUID y lo conserva durante errores/reintentos. El servicio normaliza el contenido y crea de forma atómica con índice único parcial: misma clave y contenido devuelve el gasto existente; misma clave con otro contenido se rechaza; claves diferentes permiten dos gastos legítimos iguales. Las filas anteriores conservan NULL en ambas columnas, sin reconstrucción retroactiva de identidades. Los pagos de gastos mantienen su idempotencia propia.

### Compatibilidad y validación

Los nuevos formularios usan la protección CSRF compartida y request.state.admin_remote. En remoto no se renderizan acciones nuevas y el servidor rechaza tanto los formularios como los POST; no se amplían permisos. La interfaz reutiliza componentes móviles y no incorpora JavaScript ni dependencias externas.

Pruebas: oráculos monetarios independientes, HTTP completo, envío real en navegador, SQL directo, transiciones auditadas, cierre/PDF, UUID concurrentes, exceso de fianza, devoluciones parciales/acumuladas, aplicación, rollback, migración y downgrade. Los resultados exactos, manifiesto SHA256, inventario SQL y guía sintética se conservan en el expediente aislado de esta corrección. La batería general se contrasta con el commit base; no se cambian expectativas de fallos abiertos.

### Despliegue y reversión pendientes

No ejecutar este candidato sin autorización y respaldo consistente. Antes del despliegue, comprobar HEAD, hashes y revisión económica exacta 6cd3e580fa45; el único destino permitido es 7de4f691ab56. No usar head/heads, stamp ni la rama fiscal. El preflight rechaza historial incompatible; no repara ni elimina filas para pasar.

El downgrade conserva datos anteriores y rechaza eliminar decisiones o identidades nuevas: basta una fila en booking_economic_operations o un gasto con request_key para impedirlo. Sin nuevas operaciones se puede revertir dirigidamente a 6cd3e580fa45 y restaurar código compatible, tras comprobar que no hay escritores. Con operaciones posteriores, preservar la base vigente y preparar recuperación hacia delante; no restaurar automáticamente una copia antigua. La prueba aislada de error después del DDL demuestra rollback de esquema completo.
