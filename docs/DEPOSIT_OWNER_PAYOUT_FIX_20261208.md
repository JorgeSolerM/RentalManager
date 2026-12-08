# A-02-R1 — Fianza aplicada y devolución restante

Estado: corrección desplegada el 8 de diciembre de 2026. Validación funcional manual
integral pendiente; el piloto económico sigue sin autorizar.

## Causa y corrección

`OwnerPayoutBalanceService.pending_returns` identificaba los cobros con alguna
asignación liquidada y bloqueaba cualquier devolución de esos cobros. Un mismo
cobro puede contener fianza en custodia y una asignación aplicada a un extraordinario.
Devolver el remanente de fianza no revierte la asignación del extraordinario.

La consulta ahora relaciona conjuntamente el cobro original y el cargo devuelto
con las asignaciones históricas liquidadas a ese propietario. Conserva los filtros
de devolución contabilizada y asignación aún no consumida. No consulta la política
actual para reinterpretar históricos ni excluye globalmente las fianzas.

No cambian cálculos de disponibilidad, atribución, honorarios, gastos, obligaciones,
custodia, transacciones, controles de pago, CSRF, JWT o acceso remoto. Los servicios
de revisión y registro reutilizan esta misma función. La consulta requiere dos
SELECT en vez de tres. No hay migración, nuevas tablas, índices, triggers o dependencias.

## Casos y garantías

- Caso auditado: fianza 100+200, devolución 100, aplicación 80 y devolución 120;
  cerrar y pagar deja de bloquearse por la devolución ajena al cargo liquidado.
- Caso solicitado: fianza 300, aplicación 100, devolución 200; custodia y deuda 0.
- Con honorarios 10 % y gasto 20, la obligación total es 70; al 50/50, 35 por titular.
- Con honorarios/gastos cero puede ser 100; no se presupone esa atribución.
- Fianza aún en custodia, inexistencia de obligación, borradores, devoluciones
  de rentas pendientes y fondos insuficientes siguen impidiendo pagos indebidos.
- Las devoluciones de cargos históricamente liquidados siguen bloqueando aunque
  posteriormente cambie su política. Una fianza excepcionalmente liquidada tampoco
  queda exenta por su tipo: se preserva el rechazo de su devolución ordinaria.

## Regresión reproducible

`tests/integration/api/test_deposit_owner_payout_regression.py` contiene 19 casos:
propietario único/copropiedad, devolución antes/después del cierre, aplicación y
devolución sucesivas, honorarios, gastos, custodia, límites, histórico, duplicados,
concurrencia y rollback. La regresión principal falla sobre el código anterior.

`tests/integration/api/test_deposit_owner_payout_browser.py` ejecuta el circuito
mediante formularios nativos, usando `tests/frontend/deposit_owner_payout.cjs` y
el servidor efímero existente. Requiere `RM_RUN_BROWSER=1`, Edge/Playwright y los
recursos locales de prueba ya disponibles; no introduce dependencias del producto.

La simulación anual reutilizada conserva sus 514 comprobaciones independientes y
repite los 20 pagos bloqueados. Los fondos que quedan en custodia no se utilizan.
La evidencia, manifiesto, comparativa individual y guía están en
`data/runtime/deposit-payout-fix-20261208/`. No integrar los cambios pendientes de
inquilinos ni el parche Cache-Control con esta corrección.

## Cierre del despliegue

La repetición general, con ambos fixtures históricos preparados desde el inicio,
supera 1.653 pruebas Python. Frontend: 48 superadas y una prueba condicional de
disposición visual omitida, documentada por requerir su servidor específico.

El archivo instalado supera 109 pruebas posteriores en bases aisladas (incluidas
las 20 específicas), las 514 verificaciones anuales y los 20 pagos antes bloqueados.
El caso de fianza 300, aplicación 100 y devolución 200 conserva custodia y deuda
a cero; con honorarios y gastos del escenario corresponde pagar 35 por copropietario.

Alembic permanece en 8ef507a2bc67; no se ejecutan migraciones productivas.
La integridad SQLite y la conservación de datos se verifican antes y después.
Solo se reinicia administración. Los respaldos y la reversión exclusiva del archivo
están documentados en data/runtime/deposit-payout-deploy-20261208/ROLLBACK.txt.
No restaurar una base antigua sobre operaciones posteriores legítimas.

La guía sintética definitiva está disponible en http://127.0.0.1:8769/__validation/.
La comprobación real de iCal sigue pendiente sin exponer tokens. Se conserva el
503 transitorio observado sin atribuirle una causa no demostrada.
