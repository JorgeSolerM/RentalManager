# PWA administrativa, exclusivamente en línea

El manifiesto `/static/pwa/admin.webmanifest` se enlaza únicamente cuando
`request.state.admin_remote` es verdadero. Utiliza credenciales de origen,
`id` estable, inicio `/gantt/`, alcance `/` del mismo origen, idioma español,
orientación libre y presentación standalone. La web pública tiene otro árbol
estático y no incorpora estos enlaces. No se amplía la lista de rutas remotas.

No hay service worker, Cache Storage, IndexedDB, localStorage ni sesión propia.
Manifest, iconos y scripts conservan JWT y `private, no-store` del middleware.
No hay excepciones de autenticación para facilitar la instalación. CSP, CSRF,
la lista de identidades y el bloqueo remoto de escrituras no se modifican.

La opción del menú solo aparece después de `beforeinstallprompt`; nunca se
invoca un diálogo sin pulsación. La opción desaparece después de usarla.
Sin soporte del evento, utilizar el menú de instalación del navegador.
El cierre o la instalación no borran ni reemplazan cookies de Cloudflare.

## Privacidad y ciclo de vida

Al detectar desconexión se descarta el contenido renderizado y se muestra
un aviso genérico. Una apertura en frío sin conexión muestra el error nativo
del navegador: no existe una copia offline. En standalone se descarta también
al ocultar la ventana y se recarga al regresar; un retorno desde BFCache fuerza
recarga. La recarga sigue el flujo ordinario de autenticación del servidor.

Esto no puede retirar instantáneamente información ya vista o capturada ni
detectar por sí solo una revocación mientras la ventana permanece activa y
sin nuevas solicitudes. No es un sustituto de Access, de la revocación de
sesiones ni del bloqueo de pantalla. Las miniaturas del sistema operativo y
el intercambio de sesiones entre aplicaciones requieren prueba física.

## Instalación y actualización

En Chrome Android normal: abrir el origen administrativo, completar Google y
MFA, abrir Gantt y elegir Instalar RentalManager si aparece. Alternativa:
menú ⋮ de Chrome → Añadir a pantalla de inicio / Instalar aplicación.
Si solo ofrece un acceso directo, documentar ese resultado; no desproteger
el manifiesto, los iconos o el origen para forzar un WebAPK.

No se garantiza compartir sesión Chrome/PWA. Comprobar cierre, reapertura,
caducidad, revocación y ambos factores en el teléfono antes de afirmar esa
compatibilidad. Apple dispone de icono de 180 px; instalación y sesiones en
iOS quedan fuera de la validación Android y pendientes de prueba física.

Las revisiones del JS/CSS deben cambiar su query de versión en base.html.
Para iconos nuevos, usar nombres versionados y actualizar el manifiesto;
conservar su id. El navegador decide cuándo refrescar metadatos de instalación.
No hay cachés propias que purgar ni workers antiguos registrados por esta PWA.
La PWA no debe eliminar almacenamientos ajenos.

## Pruebas

`tests/integration/test_admin_pwa.py` comprueba JWT, permisos, no-store,
dimensiones y ausencia de mecanismos de almacenamiento. La prueba real de
navegador `tests/frontend/admin_pwa.test.cjs` exige RM_PWA_TEST_URL sobre una
instancia sintética localhost, RM_PWA_EVIDENCE_DIR y un proveedor sintético
HTTPS de autenticación configurado mediante RM_PWA_AUTH_TEST_URL.
RM_LAYOUT_BOOTSTRAP_DIR permite suministrar el CDN autorizado al navegador
en entornos sin salida de red, sin cambiar CSP.

Los adaptadores de pruebas, claves efímeras y perfiles de navegador nunca se
despliegan. Una simulación de redirección no prueba Google ni MFA reales.

Fuentes: https://web.dev/articles/install-criteria,
https://developer.mozilla.org/en-US/docs/Web/Progressive_web_apps/Manifest,
https://web.dev/articles/manifest-updates.
