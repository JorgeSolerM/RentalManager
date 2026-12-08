# D2 — Motor documental sintético

Estado: desplegado el 08/12/2026, revalidado contra `01ca2cc847ae4dea166423e7accf517569e379ec`.
Migración dirigida `8ef507a2bc67` → `9fa618b3cd78`; respaldo y reversión privada en
`data/runtime/document-d2-resume-20261208/`. Se instaló también el destino efectivo
de app_factory, conservando el diagnóstico de readiness. Solo se reinició administración.
Integridad SQLite y conservación de datos/esquema anteriores verificadas; biblioteca
vacía en producción. D3 permanece aislado. La emisión real sigue deshabilitada.
No contiene contratos jurídicos aprobados ni permite familias de emisión real.
Todos los Word se identifican como **EJEMPLO SINTÉTICO — SIN VALIDEZ CONTRACTUAL**.
La recuperación de los originales de OneDrive sigue pendiente.

## Arquitectura y alcance

- Una estructura versionada por familia ordena posiciones de cláusulas, obligatoriedad,
  variantes predeterminadas, anexos y variables obligatorias. No hay una plantilla
  completa por combinación contractual.
- Una cláusula tiene identificador, variante, idioma, categoría y versiones inmutables.
  Editar crea otra versión en borrador. Aprobar, desactivar o retirar no reescribe
  documentos emitidos. Una traducción puede referenciar su versión fuente aprobada.
- Solo se componen versiones aprobadas y activas del mismo idioma. No hay traducción
  automática ni sustitución silenciosa por otro idioma o variante.
- La maestra DOCX se valida y conserva por SHA-256 al crear cada versión de familia,
  incluso cuando se utiliza la maestra sintética incluida. Actualizar el programa
  no debe cambiar la maestra de una versión ya creada.
- El motor admite párrafos, tablas, espacios de firma y saltos de página. Conserva
  las partes autorizadas de la maestra, estilos, encabezados, pies e imágenes.
  Renumera cláusulas y anexos seleccionados y resuelve referencias simbólicas.
- Se utiliza OOXML declarativo y bibliotecas estándar de Python. No se añade
  `docxtpl`, Jinja ejecutable en Word ni dependencia nueva. Jinja se utiliza
  únicamente como en las páginas HTML existentes de administración.

## Componentes

| Componente | Responsabilidad |
|---|---|
| `models/document.py` | Cuatro modelos exclusivamente documentales |
| `services/document_rules.py` | Catálogo tipado, validación de configuración y bloques |
| `services/document_service.py` | Versiones, predeterminados, lectura explícita de datos, composición, archivo y emisión |
| `services/document_docx.py` | Validación del paquete OOXML y generación sin ejecución de código |
| `api/routers/documents.py` | Formularios y descargas locales protegidos por middleware existente |
| `templates/pages/documents.html` | Biblioteca, editor, estructura, selección, revisión e historial |
| `database/document_schema_v1.py` | DDL congelado y defensas de la revisión documental |

Se reutilizan `get_db`, SQLAlchemy, el layout administrativo y menú, CSRF,
`request.state.admin_remote`, Cache-Control, el formateador de dirección existente
y los modelos de personas/reservas/inmuebles/propietarios/condiciones pactadas.
No se llaman servicios de contabilización, cobros, custodia, liquidaciones o pagos.

## Configuración y datos pactados

La resolución es general → inmueble → habitación → datos de la reserva seleccionada
→ selección final revisada. Las reglas de compatibilidad y obligatoriedad siempre
se validan en servidor. La procedencia de cada valor queda en la vista previa y
en la instantánea archivada.

Cada revisión de predeterminados sustituye el perfil completo de ese nivel; las
claves omitidas heredan del nivel anterior. `false` excluye una cláusula opcional;
`null` deja una variable sin informar. Cero y falso no se confunden con ausencia.

El catálogo controlado admite texto, importes decimales exactos, enteros, fechas,
booleanos y opciones. La renta y fianza se obtienen solo de una versión confirmada
de condiciones pactadas elegida explícitamente. No se deducen de `Booking.price`,
precio base de habitación, cargos, cobros o dinero en custodia.

La persona debe estar vinculada como inquilina a la reserva. El propietario elegido
debe estar vinculado al inmueble; esto **no acredita representación jurídica** ni
convierte automáticamente a un propietario económico en arrendador contractual.
Se requiere revisar dirección, fechas, sujetos y representación.

Se conservan cuatro conceptos separados:

1. Procedencia de la reserva.
2. Pago inicial.
3. Pago de mensualidades.
4. Constitución de fianza.

HousingAnywhere, Flatio, Spotahome, transferencia, adeudo y otras modalidades son
opciones técnicas, sin textos contractuales inventados. La variable de empadronamiento
describe una selección documental; no concede ni limita derechos legales.

## Reglas y DOCX

Variables: `{{tenant.name}}`, `{{terms.rent}}`, etc., exclusivamente del catálogo.
Referencias: `{{ref:objeto}}` y `{{annex:inventario}}`. Una referencia a un bloque
excluido o del tipo incorrecto impide generar. Dependencias e incompatibilidades
usan identificadores o `identificador:variante`; se rechazan ciclos.

La maestra requiere un párrafo independiente `[[CLAUSES]]`. Los marcadores de
variables deben estar completos en un mismo run de Word. No se reparan silenciosamente
marcadores fragmentados entre estilos. Los bloques de firma son espacios sintéticos,
no firmas digitales ni imágenes de firmas reales.

La vista previa web muestra texto, tablas y valores resueltos; no pretende reproducir
la paginación de Word. El DOCX descargado antes y después de confirmar es exactamente
el mismo, comprobado por hash. La confirmación concurrente es idempotente mediante
actualización condicional del mismo registro.

La renderización con LibreOffice se utiliza exclusivamente para QA de los ejemplos
en el laboratorio. No se implementa todavía exportación PDF ni se añade LibreOffice
como dependencia del servidor administrativo.

## Persistencia y SQL

Migración dirigida: `8ef507a2bc67` → `9fa618b3cd78`, sin dependencia de la rama fiscal.
Cuatro tablas nuevas y tres índices únicos implícitos de SQLite:

- `document_versions`: versiones de cláusulas y familias.
- `document_defaults`: revisiones inmutables de predeterminados.
- `document_records`: instantánea y hash de cada vista previa/emisión.
- `document_uses`: versiones incluidas, con claves foráneas restrictivas.

Once triggers nuevos, solo sobre esas tablas:

| Protección | Cantidad |
|---|---:|
| Nueva versión solo en borrador; nuevo documento solo como vista previa | 2 |
| Actualización de versión solo para estados/activación permitidos | 1 |
| Documento solo puede pasar de vista previa a emitido con versiones aprobadas | 1 |
| No añadir versiones a una composición ya emitida | 1 |
| Prohibición de borrar las cuatro tablas históricas | 4 |
| Predeterminados y composición no actualizables | 2 |

La migración no modifica ninguna tabla ni trigger económico. El downgrade solo
funciona si las cuatro tablas documentales están vacías. Si hay historial, incluido
un borrador, se niega a borrarlo. No se debe restaurar una base antigua sobre
operaciones legítimas posteriores.

## Privacidad y permisos

- Archivos en `documents-private` junto a la base, fuera de `static` y rutas públicas.
  Nombres generados a partir de UUID o SHA-256; no se aceptan rutas del navegador.
- Comprobación de pertenencia al directorio, rechazo de enlaces simbólicos y
  verificación SHA-256 en descarga. Artefactos de una transacción revertida se eliminan.
- Rutas documentales exclusivamente locales. Se exige el estado explícito del
  middleware administrativo y CSRF en las escrituras. Un JWT remoto válido no
  habilita generación, consulta ni descarga documental en D2.
- Se mantiene la frontera de confianza local existente; no se crea un sistema
  de identidad adicional. No se amplía la lista de rutas remotas autorizadas.
- Respuestas privadas `no-store`; sin Cache Storage, IndexedDB, localStorage ni
  service worker documental. No se modifica la PWA.
- DOCX: límites de tamaño/expansión/entradas, sin rutas fuera del paquete,
  relaciones externas, macros, objetos incrustados, ActiveX, custom XML, comentarios,
  revisiones activas, entidades XML o campos de ejecución. Solo PAGE/NUMPAGES.
  Esta validación estructural no sustituye un antivirus para originales desconocidos.
- Originales reales, archivos privados y bases no se incorporan a Git. La maestra
  del repositorio es sintética y reproducible con `scripts/build_document_example_master.py`.

## Interfaz mínima

`/documents` es el acceso local. Permite crear, editar mediante versión, aprobar,
retirar, activar/desactivar y consultar versiones. Las estructuras ofrecen casillas
de inclusión, obligatoriedad y anexo, orden y selector de variante. La composición
ofrece selectores, casillas, texto, importes y fechas. Las reglas avanzadas, bloques
de tabla y perfiles predeterminados usan JSON validado, sin editor visual genérico.

Los documentos sintéticos se pueden vincular a una reserva mediante ID verificado.
La integración final desde la ficha de reserva y los textos reales se completarán
en D3; este candidato no modifica el router ni la ficha de reservas, donde existe
trabajo pendiente de reutilización de inquilinos.

## Verificación y límites para D3

Las pruebas nuevas cubren composición, datos ausentes, orden, referencias, perfiles,
versiones, SQL directo, retiro, traducciones, subida insegura, manipulación de rutas,
hashes, rollback, concurrencia, formularios, CSRF, JWT remoto y ausencia de escrituras
económicas. La migración se ensaya con oráculo independiente de filas y SQL anterior.
El navegador usa solo el servidor aislado y datos sintéticos.

Antes de D3 deben recuperarse los originales de OneDrive y decidirse las cláusulas
y variantes vigentes, obligatoriedad, traducciones, sujetos/representación, datos
faltantes y plantillas maestras definitivas. No se presupone que una copia reciente
sea la versión contractual válida. Quedan fuera: PDF definitivo, firmas electrónicas,
editor Word/WYSIWYG, validación jurídica y contratos reales. La fidelidad a documentos
originales aún no accesibles no se da por comprobada.

El circuito económico, su entorno sintético y su revisión manual permanecen
independientes. El piloto económico sigue sin autorización.
