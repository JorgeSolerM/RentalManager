# Roadmap de RentalManager

## Prioridad vigente — 28/11/2026

Base del desarrollo 4.4: `b1cc9f9b7c39f81dbf06053d9f09cd363847a8d0`. Acceso remoto de consulta
y adaptación móvil cerrados. Subfase económica 4.3 desplegada y verificada el
26/11/2026 mediante la revisión económica `5bc2d479ef34`.

Orden aprobado:

1. 4.3 completada: autorización y aplicación diferenciadas de compensaciones.
2. 4.4 completada y desplegada: regularización posterior; revisión `6cd3e580fa45`.
   Véase [tratamiento y límites](OWNER_RECOVERY_ADJUSTMENTS.md).
3. Auditoría integral de arquitectura, optimización y deuda técnica (planificada,
   no iniciada): duplicidades, código muerto, complejidad, arquitectura,
   dependencias, consultas SQL, plantillas, CSS, JavaScript, rendimiento, pruebas
   y crecimiento histórico. Identificar funcionalidades y soluciones
   sobredimensionadas respecto a las necesidades reales del proyecto.
4. Refactorización y optimización según los hallazgos priorizados de la auditoría,
   con comprobación de comportamiento y seguridad.
5. Validación funcional integral manual del bloque económico y del conjunto.

No adelantar la validación manual integral. 4.2 (comisiones bancarias) está
descartada; el bloque económico previsto está implementado, pendiente de validación funcional manual integral.
Se congela la incorporación de nuevas funcionalidades. La auditoría será el siguiente bloque y no se ha iniciado. VERI*FACTU y la revisión fiscal `a01729dbe348`
siguen fuera de alcance. Los apartados históricos siguientes no alteran este orden.


## Estado operativo — 19/11/2026

El detalle histórico se conserva debajo. Para despliegues, distinguir código
implementado de comportamiento realmente cargado por cada servicio.

- Geolocalización y calendario de colaboradores: checkpoints cerrados; el botón
  «Actualizar ubicación» está publicado con router, contexto, HTML y JavaScript compatibles.
- Estabilidad, bloque 1 fase 2: diagnóstico JSON rotado, health local, manifiestos
  por servicio e instrumentación iCal implementados y validados: batería final
  consolidada de 229 tests Python y 19 JavaScript.
  **Activados en producción el 19/11/2026** tras autorización: administración/web
  con health y logs privados; iCal conserva su adaptador ya validado.
  Validación visual aprobada y cierre Git autorizado. Reversión por servicio preparada.
- Producción: reinicios autorizados de administración/web, sin migraciones ni
  cambios de negocio. iCal no se reinició ni modificó durante esta activación.
- VERI*FACTU: pausado expresamente. No bloquea el resto del proyecto.

Procedimiento y limitaciones: [Diagnóstico operativo](OPERATIONAL_DIAGNOSTICS.md).

## Objetivo

Este documento define la evolución prevista del proyecto.

No representa un compromiso inamovible.

Su finalidad es ayudar a priorizar el desarrollo y mantener el foco en las funcionalidades que aportan mayor valor al gestor.

---

# Estados

Cada funcionalidad utilizará uno de los siguientes estados:

✅ Completado

🚧 En desarrollo

📋 Planificado

💡 Idea futura

---

# Módulo 1 — Núcleo

## Propiedades

✅ Gestión de propiedades

✅ Alta

✅ Edición

---

## Habitaciones

✅ Gestión de habitaciones

✅ Workspace de habitación

✅ Estado actual

📋 Fotografía principal

📋 Configuración

---

## Reservas

✅ Crear reserva

✅ Editar reserva

🚧 Cancelación / eliminación (según modelo de autoridad)

📋 Validaciones de interfaz

📋 Mensajes de confirmación

📋 Historial de cambios

---

## Huéspedes

✅ Creación automática

✅ Reutilización

📋 Ficha completa

📋 Búsqueda avanzada

---

# Módulo 2 — Plataformas

📋 Gestión de plataformas

📋 Iconos

📋 Configuración

📋 Credenciales

📋 Estado de conexión

---

# Módulo 3 — Sincronización

📋 Importación iCal

📋 Exportación iCal

📋 Sincronización manual

📋 Sincronización automática

📋 Comparación de cambios

📋 Historial de sincronizaciones

📋 Registro de errores

---

# Módulo 4 — Motor de reglas

📋 Estado operativo

📋 Detección de overbooking

📋 Conflictos entre plataformas

📋 Conflictos manuales

📋 Recomendaciones automáticas

📋 Cálculo de confianza

---

# Módulo 5 — Incidencias

📋 Lista global

📋 Incidencias por habitación

📋 Resolución

📋 Historial

📋 Seguimiento

---

# Módulo 6 — Dashboard

📋 Estado general

📋 Indicadores

📋 Próximas entradas

📋 Próximas salidas

📋 Alertas

📋 Actividad reciente

---

# Módulo 7 — Calendario

📋 Vista mensual

📋 Vista Gantt

📋 Filtros

📋 Colores por plataforma

📋 Colores por estado

📋 Navegación rápida

---

# Módulo 8 — Gestión documental

📋 Fotografías

📋 Contratos

📋 Inventarios

📋 Documentación

---

# Módulo 9 — Estadísticas

📋 Ocupación

📋 Ingresos

📋 Duración media

📋 Plataformas

📋 Rentabilidad

---

# Módulo 10 — Automatizaciones

💡 Avisos

💡 Limpiezas

💡 Recordatorios

💡 Revisiones

💡 Informes periódicos

---

# Módulo 11 — API

💡 API pública

💡 Webhooks

💡 Integraciones externas

---

# Prioridad histórica del núcleo (sustituida por el orden vigente)

La prioridad inmediata del proyecto será completar el núcleo funcional antes de desarrollar módulos avanzados.

Orden previsto:

1. Finalizar el módulo de Reservas.

2. Diseñar e implementar la sincronización iCal.

3. Construir el motor de reglas.

4. Implementar el sistema de incidencias.

5. Desarrollar el Dashboard basado en el estado operativo.

Todo nuevo desarrollo deberá contribuir al avance de estos objetivos.

---

# Funcionalidades diferenciales

RentalManager pretende diferenciarse de otros gestores mediante:

- Respeto de la autoridad de los datos.

- Estado operativo calculado.

- Detección automática de conflictos.

- Recomendación de acciones.

- Gestión centralizada de múltiples plataformas.

Estas funcionalidades tendrán siempre prioridad frente a mejoras únicamente estéticas.

---

# Regla de planificación

Antes de comenzar un nuevo desarrollo deberá comprobarse:

- que la funcionalidad pertenece al Roadmap;

- que su prioridad es adecuada;

- que no contradice la Visión, el Dominio ni la Arquitectura del proyecto.

El Roadmap será revisado y actualizado al finalizar cada sprint importante.

## Pendiente: informes económicos (sin implementación en Categorías de gasto)

- Gastos: filtros por periodo, finca, propietario, proveedor, categoría y estado
  de pago. Columnas: fecha, finca, proveedor, concepto, categoría, base, IVA,
  retención, total, pagado y pendiente. Exportaciones PDF y XLSX.
- Ingresos: fuente Payment + PaymentAllocation (cobros reales, no rentas teóricas).
  Filtros por periodo, finca, propietario, inquilino, concepto y método.
- Combinado: ingresos menos gastos y resultado por finca, propietario y periodo.
- Excel será XLSX real, con fechas e importes tipados, filtros y totales; nunca
  un CSV renombrado. No se implementan informes ni exportadores en este bloque.
- Reconciliación futura: Proveedor NetFincas → Provider → ExpenseCategory.
  No importar proveedores históricos todavía.


## Estado del candidato de correcciones A-01/A-02/M-01 — 29/11/2026

Implementadas en entorno aislado la protección SQL del histórico, las operaciones mínimas de cargos extraordinarios/fianzas y la idempotencia del alta de gastos. Pendientes de revisión y autorización de despliegue. No se declara cerrado el resto de incidencias de auditoría ni validado funcionalmente el bloque económico. El piloto continúa sin autorizar y permanece congelado el desarrollo de nuevas funcionalidades.

## Estabilización del circuito económico — 02/12/2026

El bloque A-01/A-02/M-01 anterior está desplegado en 7de4f691ab56 y publicado en 1c9937205ad6b00f1f5e01b0f822283399eb5859. El estado pendiente indicado en la entrada del 29/11 es histórico.

El candidato aislado de estabilización repara M-02, los contratos de M-06/B-01, reduce consultas duplicadas de M-04 y corrige la transición temporal de titularidades. Su informe y manifiesto se encuentran en `data/runtime/stabilization-20261202`. No está desplegado. Las lecturas globales y su coste residual se documentan explícitamente. M-03, M-05 y B-02 siguen abiertos; el 503 transitorio continúa sin causa demostrada.

No se incorporan funcionalidades nuevas. La revisión manual integral y la autorización del piloto siguen pendientes. Cualquier despliegue requiere revisión del informe definitivo, respaldo consistente y autorización.

## Despliegue de estabilización — 03/12/2026

El candidato stabilization-20261202 está instalado en 8ef507a2bc67. Se conservan 87 tablas, 182 índices, 171 triggers y todas las filas; solo cambia el guard de titularidades. La rama fiscal no se ejecutó. Véase STABILIZATION_20261202.md para el cierre y las limitaciones. Siguen abiertas M-03, M-05, B-02, la deuda de escala M-04, el 503 sin causa demostrada y la comprobación real iCal. No se inician nuevas correcciones. La validación manual integral y el piloto siguen pendientes.
