# Estabilización M-02, M-04, M-06 y B-01 — candidato aislado

Base: `1c9937205ad6b00f1f5e01b0f822283399eb5859`. No desplegado. Piloto no autorizado.
Los resultados finales y manifiesto se entregan en `data/runtime/stabilization-20261202`.

## Reparación histórica autorizada

Antes:

```text
b1283aedf459 ── a01729dbe348 (13 tablas comunes + 4 fiscales)
       └── ... ── 6cd3e580fa45 ── 7de4f691ab56
```

Después:

```text
b1283aedf459 ── a01729dbe348 (extensión opcional de 4 tablas)
       └── ... ── 6cd3e580fa45 ── 70a1b2c3d4e5 ── 7de4f691ab56 ── 8ef507a2bc67
```

Solo se modifican dos migraciones históricas, con autorización excepcional:

* `7de4f691ab56`: depende del núcleo compartido; valida su estructura antes de escribir;
  admite el marcador fiscal preexistente junto al económico. Conserva sus 65 reglas SQL,
  DDL, preflight de datos y negativa a borrar decisiones económicas.
* `a01729dbe348`: delega las 13 tablas comunes a una definición congelada y solo crea
  las cuatro tablas fiscales. Requiere que la revisión económica común haya sido aplicada
  explícitamente. Su downgrade no elimina el núcleo compartido y rechaza historial fiscal.

No se añade retroactivamente `depends_on` a la rama fiscal: eso haría que Alembic supusiera
aplicados nuevos ancestros en instalaciones con el antiguo marcador fiscal. Se conserva
su ascendencia real y se verifica el prerrequisito al ejecutar la extensión futura. Las
pruebas cubren tanto la rama fiscal antigua como la extensión nueva, solo en SQLite sintético.

La revisión `8ef507a2bc67` es necesaria para instalaciones ya situadas en `7de4f691ab56`:
Alembic no ejecuta de nuevo el antecesor intercalado. Verifica las tablas, índices, restricciones,
las 65 protecciones previas y la integridad. Recupera, si falta, el trigger histórico
`transfer_incident_blocks_compensation`, que la antigua revisión 289 instalaba condicionalmente.
No corrige filas, no recrea tablas existentes y rechaza conjuntos parciales o incompatibles. Tras verificar el esquema, reemplaza atómicamente el guard de titularidades descrito más abajo.

La definición compartida no importa modelos de aplicación. Reutiliza el SQL congelado de
las migraciones históricas para los guards posteriores; no mantiene copias alternativas de
reglas de negocio. La comparación de pruebas normaliza únicamente el orden de restricciones
independientes y las comillas de identificadores. No omite columnas, CHECK, FK, índices ni triggers.

## Inventario y tamaño del esquema

Comunes: fee_compensation_runs, invoice_issuer_profiles, invoice_series,
owner_fiscal_identities, management_fee_invoices, management_fee_invoice_lines,
fee_tax_configurations, fee_funds, fee_obligations, invoice_rectification_notices,
management_fee_invoice_sources, fee_compensations, fee_obligation_adjustments.

Exclusivamente fiscales: fiscal_chain_states, invoice_fiscal_records, fiscal_submissions,
fiscal_submission_attempts. Ninguna entra en la instalación económica nueva.

* Económica nueva: 83 tablas, 179 índices y 167 triggers.
* Copia equivalente a producción: 87 tablas, 182 índices y 171 triggers, antes y después.
* La diferencia son exactamente 4 tablas, 3 índices y 4 triggers fiscales preexistentes.
* No cambia el número de protecciones SQL: se sustituye el guard de titularidades por la transición estricta descrita abajo.

## Reutilización y rendimiento

Se conserva la fórmula de saldos. `charge_balance` reutiliza los efectos de fianza que ya
ha leído; pendientes calcula cada saldo una sola vez. Las proyecciones de pérdidas y
compensaciones reciben el contexto de recuperaciones y regularizaciones ya cargado en
la misma operación. No hay caché global ni datos reutilizados entre transacciones.

Con cuatro cargos y una incidencia sintéticos: resumen 14→10 SELECT; pendientes 22→9;
saldo de propietario 21→15. Los resultados económicos coinciden. Los tiempos se registran
como observaciones, no como garantía de carga productiva. Se mantienen lecturas globales
para bloqueos sin atribución y fingerprints: filtrarlas indiscriminadamente podría ocultar
fondos pendientes. No se afirma que estas proyecciones sean de coste constante para todo tamaño.

## Contratos de pruebas

* JWT futuros se construyen al ejecutar cada prueba, no al recolectar la batería.
* Formularios positivos envían el CSRF global; las pruebas negativas siguen usando tokens
  incorrectos, origen incompatible o ausencia de protección. Origin `null` no se equipara
  al origen local aunque Sec-Fetch-Site diga same-origin.
* Se verifica la geometría inversa del Gantt ejecutando JavaScript, sin exigir una cadena
  de implementación antigua. Sidebar se verifica por clases, navegación y contenido visible.
* El presupuesto de habitaciones identifica la consulta fija de titularidades y prueba
  1, 6 y 30 habitaciones; no permite una consulta de plataformas por habitación.
* Cache-Control se interpreta por directivas: private y no-store obligatorios, public
  prohibido. Hay negativos que comprueban que cabeceras inseguras fallan.
* Los cambios de reutilización de inquilinos no se incorporan al candidato. Su compatibilidad
  y la corrección puntual del contrato de sus tres pruebas se entregan en una copia separada
  y un parche independiente, dejando los archivos originales intactos.

El error 503 transitorio permanece documentado sin causa demostrada. M-03, M-05 y B-02
siguen abiertos. La auditoría tiene 12 incidencias; no equivalen a los 12 fallos de pruebas.

## Corrección de la transición de titularidades

Causa: `OwnerSettlementService.version_ownership` finaliza las filas activas y crea una
nueva distribución en `financial_transaction` (BEGIN IMMEDIATE, commit único, rollback
completo). El modelo actualiza `updated_at` con CURRENT_TIMESTAMP. El trigger
`a01_property_ownerships_update`, de 7de, exigía conservar ese campo incluso en la excepción
para finalizaciones legítimas. La prueba antigua pasaba si ambas operaciones caían en el
mismo segundo. El servicio y su marca temporal son correctos; la excepción SQL era demasiado
restrictiva y además no delimitaba expresamente activa→finalizada.

La revisión nueva aún no desplegada `8ef507a2bc67`, dependiente solo de `7de4f691ab56`, reconcilia el esquema y sustituye un
único trigger. No hace falta otra revisión adicional. No modifica ninguna otra migración histórica ni reescribe filas. Reutiliza
el SQL congelado anterior y cambia exclusivamente la condición temporal por:

* OLD.active=1, NEW.active=0 y OLD.effective_until IS NULL.
* updated_at igual a CURRENT_TIMESTAMP y no anterior a la marca previa.
* Fecha final informada y compatible con todos los periodos ya consumidos.

Permanecen inmutables id, finca, propietario, porcentaje, cuenta, inicio y fecha de creación.
La fecha final solo se establece una vez; no se puede reabrir o alterar una fila ya finalizada.
Se conservan los CHECK de rango y porcentaje, la unicidad de titular activo y el cálculo
existente que exige exactamente 100 %, propietarios distintos y porcentajes positivos.
El borrado histórico sigue bloqueado. No se desactivan triggers durante las transacciones.
El reemplazo de DDL ocurre atómicamente dentro de la migración y valida el guard previo.

No se añade tabla de auditoría: la traza existente conserva cada fila anterior con sus fechas,
propietario y porcentaje, y crea nuevas filas con sus marcas. Las liquidaciones y documentos
cerrados conservan sus snapshots y PDF. La atribución de nuevos periodos usa las nuevas filas.
No se habilita programar una vigencia futura: el servicio continúa rechazándola para no
adelantar la titularidad activa de otras pantallas. Varias transiciones ya efectivas sí funcionan.
La base no distingue quién emite SQL: el guard admite únicamente la transición semántica
permitida; no sustituye permisos ni valida una operación administrativa completa fuera del
servicio. El servicio sigue siendo la frontera transaccional del conjunto de porcentajes.

Las pruebas controlan CURRENT_TIMESTAMP en SQLite sintético antes de crear datos: mismo
segundo y segundo posterior, sin sleep ni falsificación temporal en producción. Verifican
liquidaciones posteriores de 500 € a 60/40 (300/200), los PDF previos, entrada/salida de
propietarios, rechazo de retroactividad y SQL arbitrario, porcentajes y rollback tras un
propietario inexistente. La consulta de otros guards de 7de no identifica otra igualdad
NEW.updated_at IS OLD.updated_at con esta contradicción; no se modifican otros servicios.

## Revisión individual de los 12 fallos anteriores (14 casos actuales)

| Caso original | Expectativa obsoleta | Contrato y cobertura actual | Por qué no oculta regresión |
|---|---|---|---|
| Domain PropertyService | Firma antigua con owner | Llamada a firma vigente, conserva comprobaciones de consulta/orden/actualización/estado | No cambia servicio ni resultados esperados |
| Gantt geometría | Cadena epsilon de implementación | Ejecuta JS; fecha→posición→fecha en anchos 84/116/240/480 y fracciones de día | Comprueba geometría, no texto interno |
| Geolocalización retry/origen | POST positivo sin CSRF global | Cliente envía cookie/header CSRF; negativos de origen/token permanecen | No se cambia ruta ni proveedor |
| Geolocalización guardar dirección | Escritura positiva sin CSRF | Formulario protegido y resolución de incidencia siguen exigidos | Mismas aserciones de negocio |
| Geolocalización deshabilitada | No llegaba al bloqueo funcional por faltar CSRF | Petición válida verifica que no se llama al proveedor | No se elimina el bloqueo ni la comprobación |
| Master calendars | Meta referrer antigua | Cabecera HTTP same-origin y origen configurado | No permite filtrar referrer a otro origen ni confiar en Host |
| NetFincas privacidad | Igualdad literal no-store | private/no-store obligatorios, public prohibido; negativos | Mantiene y prueba garantías de caché |
| NetFincas same-origin | Origin:null junto a Sec-Fetch-Site:same-origin | Origen real para caso positivo, null/incompatibles siguen rechazados | No se acepta un origen opaco como local |
| Sincronización calendario habitación | Cliente sin CSRF; contaba lectura inicial de sesión | Cliente protegido, GET inicial y contador reiniciado antes de sync | Sigue verificando sesión independiente y datos confirmados |
| Rendimiento habitaciones (3 casos) | Tres consultas antes de añadir titularidades | Cuatro consultas fijas identificadas, con 1/6/30 habitaciones | No permite N+1 de plataformas, ni aumento con habitaciones |
| Sidebar compartido | Coincidencia literal de clase | Clases por tokens y elemento de navegación presente | Conserva comprobación de navegación común |
| Marca y gestor cabecera | Texto con marcado nuevo | Texto visible sin etiquetas y unicidad de identidad | No modifica presentación ni duplica identidad |

B-01 incluye además una copia de compatibilidad para los tres contratos de reutilización
de inquilinos todavía pendientes. El parche queda separado; sus fuentes originales no se
modifican. El 503 transitorio sigue sin causa demostrada. No se identifica como corregido.

## Lecturas globales de M-04 y complejidad residual

`incident_state` carga incidencias, salidas y operaciones para resolver atribuciones;
`recovery_state` carga recuperaciones, atribuciones y enlaces; la proyección conserva ese
contexto global en el fingerprint. Es necesario detectar fondos sin atribución ni ámbito:
pueden bloquear a cualquier propietario. Filtrar solo por intended_owner_id los ocultaría.
Las pruebas existentes `test_global_pending_attribution_and_audit` y
`test_scoped_block_does_not_change_other_owner_rights` contrastan ambos casos.

Se eliminaron cálculos de saldo repetidos y recargas de recuperaciones/regularizaciones.
Las lecturas globales no son duplicación accidental, pero su coste proporcional al historial
y los filtros en memoria siguen siendo una optimización potencial pendiente. Un filtrado
seguro exigiría mantener explícitamente los casos sin ámbito y los fingerprints; no se
introduce ahora otro índice, caché ni proyección persistente. M-04 se informa como reducción
verificada de duplicación, con deuda de escala residual, no como rendimiento ilimitado.

## Despliegue futuro, sujeto a revisión

1. Comparar manifiesto y hashes contra el candidato aprobado y confirmar base Git y
   revisión productiva 7de. Detenerse ante cualquier diferencia no explicada.
2. Copia SQLite consistente mediante backup, respaldo de archivos y comparación de
   todas las filas por tabla, inventario completo de DDL, quick_check y foreign_key_check.
   No imprimir registros privados ni tokens. Coordinar una ventana sin escrituras.
3. Instalar exclusivamente archivos productivos del manifiesto. La reparación de a017
   se incluye como código histórico, pero NO se ejecuta en producción.
4. Ejecutar exclusivamente `alembic upgrade 8ef507a2bc67` contra la base verificada.
   Desde 7de ejecutará la reconciliación y la sustitución del guard de titularidades; nunca upgrade heads, head ni stamp.
5. Comprobar datos, esquema, guards y revisión; realizar los tests de escritura solo en
   copias aisladas. Reinicio administrativo, si hiciera falta, requerirá autorización de
   despliegue. Esta entrega no reinicia ni despliega nada.

## Reversión

Antes de operaciones posteriores, guardar evidencia del fallo y comparar las filas con
el respaldo. El downgrade 8ef→7de restaura exactamente el guard anterior, sin alterar filas, tablas o índices; reintroduce el defecto temporal y no es una solución operativa definitiva.
Puede restaurarse el código anterior verificado junto a ese retorno dirigido. No bajar
por debajo de 7de en producción: 70 preserva el núcleo y rechaza su eliminación.

Si hay operaciones legítimas posteriores, no restaurar automáticamente una copia vieja.
Conservar la base, diagnosticar en copia consistente y preferir recuperación hacia delante.
Una eventual restauración completa exige demostrar que no elimina escrituras posteriores.
La revisión común no admite un downgrade destructivo, incluso en una instalación vacía:
es una limitación deliberada para no borrar un esquema histórico adoptado.

## Límites

No se activa VERI*FACTU, no se realizan envíos fiscales/bancarios y no cambia autenticación,
CSRF, JWT, permisos remotos, web pública, iCal, DNS ni túnel. La comprobación de iCal con
credenciales reales permanece pendiente; no se extraen ni transmiten tokens. La validación
funcional manual integral y el piloto siguen pendientes de autorización del usuario.

Limitación temporal explícita: si el reloj de SQLite retrocede respecto a updated_at, la transición se rechaza; no se falsean marcas para forzarla. Cualquier ajuste del reloj del servidor queda fuera de este candidato.

Medida de escala adicional: 1, 10 y 30 incidencias extraordinarias sintéticas sin pérdidas reconocidas mantienen 10 SELECT e importes 80/800/2400 €. No constituye una cota para escenarios con numerosas pérdidas y regularizaciones; esas proyecciones conservan coste adicional por incidente y quedan como deuda de optimización documentada.

Incidencia adicional de pruebas de navegador: Edge devolvió Unable to capture screenshot al capturar, antes del envío de formularios. La reproducción pasó con --disable-gpu. Se fija ese argumento únicamente en los dos lanzadores Playwright de pruebas; se conservan todas las capturas, resoluciones y aserciones. No se modifica la aplicación ni se desactiva el sandbox del navegador. La ejecución fallida se conserva como evidencia y la integral se repite desde el inicio.

Revisión de otros recorridos: el POST de titularidades del router `owner_economy` usa `OwnerSettlementService.version_ownership`. `OwnerService.deactivate_ownership` también finaliza una fila y activa el onupdate del modelo, por lo que estaba expuesto al mismo guard temporal; la excepción corregida solo admite esa baja cuando respeta los periodos consumidos. `OwnerService.save_ownership` conserva la prohibición de reescribir porcentajes, cuenta o fechas históricas de una fila consumida. La baja aislada no reemplaza la operación de distribución completa: el servicio económico sigue rechazando repartos que no sumen el 100 %. No se modifica ninguno de estos servicios.

La causa interna del error de captura de Edge no se ha determinado. Se documenta el fallo observado y la resolución reproducida mediante renderizado sin GPU; no se atribuye a un controlador concreto ni al 503 histórico.

## Despliegue autorizado — 03/12/2026

Las referencias anteriores a candidato no desplegado describen su entrega previa. Se verificaron los 46 hashes y los 585 hashes del código certificado. Se instalaron 10 archivos productivos y se ejecutó únicamente 7de4f691ab56 → 8ef507a2bc67. No se ejecutó la rama fiscal ni se modificó manualmente alembic_version. Las dos reparaciones históricas autorizadas son exclusivamente 7de4f691ab56 y a01729dbe348.

SQLite: 87 tablas, 182 índices y 171 triggers antes y después; quick_check correcto, foreign_key_check sin incidencias. Se compararon hashes de todas las filas dentro de la transacción: no cambió ningún dato. Solo se sustituyó a01_property_ownerships_update. Las 13 tablas comunes y las cuatro fiscales preexistentes se conservaron.

Respaldo privado y evidencias: data/runtime/stabilization-deploy-20261203/backup, security-before.json, XML de tareas, production-migration.json y ROLLBACK.txt. No se incorporan a Git bases, registros privados, credenciales ni tokens. La reversión ensayada es downgrade dirigido a 7de y restauración conjunta de los archivos y del grafo anterior, preservando las filas. Reintroduce el defecto temporal anterior. Nunca restaurar una copia antigua sobre operaciones posteriores; validar en copia o preferir recuperación hacia delante.

Administración reiniciada exclusivamente: PID 10068. Web pública PID 8020 y Cloudflared PID 9156 conservados; tareas administrativa e iCal y descriptores de seguridad sin cambios. Quince comprobaciones locales responden 200 y no-store; web pública local/HTTPS 200, Access 302. iCal con identificador sintético 404: no equivale a una comprobación real extremo a extremo.

Estado individual de auditoría:

- C-02: Corregida y publicada en producciÃ³n; piloto no autorizado.
- C-01: Corregida y publicada en producciÃ³n; piloto no autorizado.
- A-01: Protecciones previas y corrección temporal de titularidades desplegadas. Validación funcional manual pendiente.
- A-02: Corregida y publicada en producciÃ³n; piloto no autorizado.
- M-01: Corregida y publicada en producciÃ³n; piloto no autorizado.
- M-02: Reparación estructural y reconciliación desplegadas en 8ef507a2bc67; rama fiscal no ejecutada.
- M-03: Abierta; no corregida en este bloque
- M-04: DuplicaciÃ³n de consultas reducida y verificada. Lecturas globales justificadas por fondos sin atribuciÃ³n/fingerprints; optimizaciÃ³n de escala residual documentada.
- M-05: Abierta; no corregida en este bloque
- M-06: Contratos obsoletos y sensibilidad temporal corregidos y verificados en baterÃ­a integral final. 503 transitorio sigue sin causa demostrada.
- B-02: Abierta; no corregida en este bloque
- B-01: Contrato de privacidad verificado; parche de tres casos de inquilinos separado y probado en copia de compatibilidad.

Se conserva por separado el parche de contrato Cache-Control de tres pruebas de reutilización: probado en copia, no mezclado con los cambios pendientes. El piloto económico sigue sin autorizar.

Rendimiento posterior, datos sintéticos: resumen 10 SELECT (33,756 ms), pendientes 9 (13,403 ms), saldo propietario 15 (32,537 ms). Saldo de reserva 575 € de cargos, 500 € recibidos, 75 € pendientes; tres cargos pendientes de 25 €. Propietario: 0 € pagado, 200 € restante, 100 € disponible, 100 € pendiente de recuperar. Los tiempos son observaciones puntuales, no garantías. No se amplía la conclusión a escenarios masivos.

Validación posterior: 1.633 casos ejecutados, 1.631 pasados y dos fallos de preparación (copia histórica SQLite y baseline archivado ausentes en el nuevo entorno). Tras incorporar esos dos recursos privados, ambos casos pasaron intactos. Se conservan el XML original y los dos rechecks; no se presenta la ejecución inicial como limpia. Sin omisiones ni fallos de código pendientes. Además, 34 casos de compatibilidad con inquilinos y cinco pruebas JavaScript superados. Dos recorridos reales de navegador, ocho resoluciones, envío y recarga correctos, sin errores JavaScript ni desbordamientos. La batería incluye CSRF, JWT, bloqueo remoto, rollback, concurrencia, inmutabilidad y conservación de documentos. git diff --check correcto.

Oráculo adicional posterior superado: fianza constituida 300 €, devolución real 100 €, custodia 200 €, pendiente de constituir 0 € y deuda del cargo original 0 €. Ejecutado exclusivamente en SQLite aislada.
