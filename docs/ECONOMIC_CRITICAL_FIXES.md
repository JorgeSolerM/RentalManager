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
