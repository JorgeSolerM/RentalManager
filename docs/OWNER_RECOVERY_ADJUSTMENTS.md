# Regularización posterior de recuperaciones — subfase 4.4

Estado: desplegado el 26/11/2026; base b1cc9f9b7c39f81dbf06053d9f09cd363847a8d0.
Revisión económica 6cd3e580fa45. La validación funcional manual integral sigue reservada para el final.

## Uso y criterio económico

Registrar primero el dinero realmente recibido mediante la recuperación existente.
En la ficha local de la incidencia, «Regularizar recuperaciones posteriores», seleccionar
recuperación, propietario de los fondos, pérdida (o parte no reconocida), importe y
justificación. No se infieren repartos entre pérdidas, propietarios o aplicaciones.
Cada decisión debe incluir evidencia; los acuerdos requieren revisión expresa.

El límite ordinario es el menor entre autorización vigente y responsabilidad residual
de esa pérdida del propietario. Puede indicarse un límite inferior documentado, nunca
superior ni creciente. Si existen aplicaciones por encima del nuevo límite, indicar
exactamente cuáles se revierten y sus importes. La restitución total de una decisión
no puede superar su recuperación asignada. Acuerdos que exijan otras operaciones
fuera de estos límites requieren revisión específica; no se simulan con este formulario.

Pérdida 100, aplicado 40: recuperación 20 atribuida a esa pérdida deja residual 80,
neto compensado 40, restitución 0. Otra recuperación 50 deja residual 30, neto 30
y restitución 10. Para responsabilidad del propietario de solo 40 sobre una incidencia
100, una recuperación puede corresponder a la parte no reconocida: debe indicarse
expresamente y no puede dejar responsabilidad residual sin fondos que la respalden.

La pérdida reconocida históricamente no cambia. Compensación neta = aplicaciones
históricas menos reversiones documentadas. OwnerPayoutBalanceService sigue calculando
pendiente = cierre menos pago válido menos compensación neta. La restitución aumenta
ese pendiente original; no crea otra deuda ni modifica el cierre. Solo un pago real
registrado por el circuito ordinario reduce después ese pendiente y los fondos.
No se registra automáticamente ningún ingreso, gasto, transferencia o payout.

## Persistencia y controles

Una tabla: owner_recovery_adjustments. Cada fila es una decisión indivisible sobre
un importe de una recuperación atribuido a un propietario. Referencias restrictivas
a recuperación, propietario, pérdida, responsabilidad y autorización, cuando existen.
La incidencia se obtiene de la recuperación, sin duplicar su identificador.

El reparto de reversión entre aplicaciones del mismo acuerdo se guarda como un mapa
JSON de identificador e importe, no como un nuevo circuito de operaciones. El servicio
y el trigger validan pertenencia, importes y límites acumulados. Este mapa evita una
segunda tabla de detalles para este caso excepcional. Su totalidad se confirma o
revierte en la misma transacción. El límite guardado es una decisión documentada,
no un contador; disponibles, revisados, residuales y netos se calculan del historial.

Una recuperación que afecta a varias pérdidas/propietarios se documenta mediante
varias decisiones explícitas. Cada decisión es atómica; el conjunto no se presenta
como confirmado hasta revisar sus importes. Los saldos no revisados conservan los
bloqueos aplicables. Revisar los fondos de un propietario no desbloquea los de otro,
ni elimina bloqueos por atribuciones o devoluciones pendientes.

Se reutilizan financial_transaction (BEGIN IMMEDIATE), request_id, fingerprint,
normalización monetaria, recuperación/atribución bancaria y saldo/pago existentes.
La clave idempotente distingue reenvíos de nuevas decisiones; una nueva clave no
permite exceder el dinero, la pérdida ni la aplicación restantes. Las huellas incluyen
las decisiones para invalidar previews concurrentes de pago y recuperación.
No se alteran registros originales, cierres ni archivos PDF previos. Los documentos
nuevos distinguen importe histórico, revertido, neto y decisiones posteriores.

La proyección owner_recovery_adjustment_state centraliza importes revisados,
reducciones, reversiones y límites. La recuperación bancaria sigue siendo su única
fuente de efectivo. No se acepta regularizar como pérdida una recepción acreditada
que ya afecta al pago efectivo. Los ingresos anteriores al reconocimiento tampoco
se vuelven a descontar. La responsabilidad asignada después de una recuperación
conserva su registro histórico y valida tanto fondos originales como saldo residual.

## Interfaz y seguridad

Componente dentro de la ficha de incidencia, sin página independiente ni JavaScript
productivo nuevo. Formularios nativos con vista previa, confirmación y CSRF común.
Se reutilizan layout, estilos móviles y navegación. Las rutas no se añaden a permisos
remotos. No se muestran acciones nuevas en modo consulta, ni se modifica JWT, MFA,
la barrera de escritura de base de datos, Cloudflare, web pública o iCal.

## Migración y operación

Migración aplicada: 6cd3e580fa45, dependiente solo de 5bc2d479ef34. Añade la tabla,
índices y triggers. Actualiza únicamente el trigger de límites de aplicaciones para
usar el neto y el límite efectivo; conserva los de inmutabilidad y los de payouts.
No ejecuta migraciones fiscales, upgrade heads ni stamp. El downgrade rechaza borrar
historia. Si la tabla está vacía, elimina solo esta ampliación y restaura el trigger anterior.

Para futuros despliegues autorizados: verificar manifiesto y versiones; detener escrituras
administrativas durante el respaldo consistente SQLite y de archivos; confirmar la
revisión única esperada; probar el respaldo; ejecutar únicamente el upgrade dirigido;
comprobar integridad y claves foráneas, filas y hashes previos; instalar el manifiesto
y reiniciar solo administración si procede. No introducir operaciones sintéticas reales.

Reversión inmediata sin operaciones posteriores: restaurar el conjunto coherente
código/base respaldado, o evaluar downgrade dirigido si el diario sigue vacío.
Con historia posterior no restaurar una base antigua perdiendo operaciones ni forzar
el downgrade: detener escrituras y preparar corrección hacia delante/reconciliación.
El despliegue conserva las filas económicas y los cierres anteriores. No se generan
operaciones sintéticas en producción. El detalle del respaldo y la comparación de
hashes permanece en el informe privado, fuera de Git.

## Cierre del desarrollo económico

Las subfases previstas están implementadas. Las pruebas automatizadas no sustituyen
la validación funcional manual del usuario, reservada para después de la auditoría
y la optimización. Se congela la incorporación de funcionalidades; la auditoría
integral es el siguiente bloque, todavía no iniciado.

La regresión del candidato suma 482 pruebas Python superadas y cinco JavaScript.
La revalidación de despliegue supera 192 pruebas y conserva únicamente los tres
fallos conocidos de Cache-Control; el cuarto fallo antiguo no reaparece. El diario
con historia rechaza el downgrade, probado exclusivamente en bases aisladas.

Cierre documental y comprobación final de disponibilidad, integridad y hashes:
28/11/2026. Se conserva la actividad posterior al despliegue; los respaldos no se
restauran automáticamente sobre datos nuevos.
