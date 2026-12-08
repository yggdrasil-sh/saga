<p align="center">
  <img src="static/icon.svg" width="96" height="96" alt="Saga">
</p>

<h1 align="center">Saga</h1>

<p align="center">
  <b>Tu casa autoalojada para servicios, notas y tareas.</b><br>
  Panel · Páginas y bases de datos al estilo Notion · Tareas · Calendario · Marcadores · Multiusuario
</p>

<p align="center">
  <a href="README.md">English</a> · <a href="README.de.md">Deutsch</a> · <b>Español</b>
</p>

<p align="center">
  <a href="https://github.com/yggdrasil-sh/saga/releases"><img src="https://img.shields.io/github/v/release/yggdrasil-sh/saga?label=versi%C3%B3n" alt="Versión"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/licencia-AGPL--3.0-blue" alt="Licencia AGPL-3.0"></a>
</p>

<p align="center">
  <a href="https://yggdrasil-sh.github.io/saga/es/">Sitio web</a> ·
  <a href="docs/es/GUIA.md">Guía</a> ·
  <a href="#inicio-rápido">Inicio rápido</a> ·
  <a href="#funciones">Funciones</a> ·
  <a href="#capturas">Capturas</a>
</p>

![Panel de Saga](docs/bilder/heute-hell.webp)

<p align="center">
  <a href="https://yggdrasil-sh.github.io/saga/video/saga-promo.mp4"><img src="docs/video/saga-promo.jpg" width="720" alt="Saga en 56 segundos: reproducir el vídeo"></a><br>
  <sub>▶ Saga en 56 segundos (vídeo)</sub>
</p>

Saga es una página de inicio y una base de conocimiento autoalojada para familias, equipos y homelabs: un panel
con todos tus servicios, páginas y bases de datos al estilo Notion, tareas, calendarios y marcadores. Cada
persona tiene su propio espacio privado, sin nube ni suscripciones, en tu propio servidor.

> **Beta:** Saga está lista para el día a día, pero aún es joven: haz copias de seguridad con regularidad; algunas
> funciones son expresamente experimentales.
> Saga seguirá en beta hasta la versión 3.0; después, todo gira en torno a la estabilidad
> ([camino hacia la 3.0](https://yggdrasil-sh.github.io/saga/es/#roadmap)).

> **Llega con Saga 2.6 (ya en `main`):** **Gjallarhorn viene activado de fábrica**: llamadas de grupo grandes a través del
> nodo integrado con hasta **16 dispositivos con vídeo o 50 solo con audio**; a través de un nodo vinculado adicional con
> UDP, hasta **25 con vídeo / 50 solo audio**. Las llamadas entre dos personas también pasan entonces por el nodo (los
> dispositivos no ven las direcciones IP). En el proxy sigue bastando **un dominio, solo el puerto 443** y WebSocket.
> Actualizar desde 2.5: ver [actualizar a 2.6](docs/en/UPGRADE-2.6.md) (en inglés).

> **Novedades de Saga 2.5:** **llamadas a través del nodo integrado Gjallarhorn**: 1:1 y en grupo, detrás de cualquier
> proxy inverso con WebSocket y por la dirección normal de Saga: **un dominio, solo el puerto 443**. Convierte un 1:1 en grupo, añade personas, pasa la llamada
> a otro dispositivo. Además, el nuevo **editor Tiptap** con edición simultánea (interruptor de administración), **chats
> modernos** con reacciones, edición y mensajes de voz (siguen cifrados de extremo a extremo), subpáginas dentro de la
> página padre, sellos de Saga como iconos de página, una galería de portadas, widgets rediseñados e importación desde
> Notion y Trilium. Actualizar desde 2.3/2.4: ver la [guía de actualización](docs/en/UPGRADE-2.5.md) (en inglés).

## Funciones

- **Panel** con mosaicos para todos los servicios, puntos de estado, favoritos, búsqueda (opcionalmente búsqueda
  web con SearXNG) y atajos de teclado
- **Servicios por grupo:** quien está en el grupo `s_nextcloud` ve automáticamente el mosaico "Nextcloud", da
  igual si el grupo es local o viene de LDAP/SSO
- **Marcadores propios** para cada usuario, visibles solo para él
- **Páginas al estilo Notion:** bloques, subpáginas, plantillas, versiones, papelera, exportación a Markdown
- **Bases de datos** con vistas de tabla, tablero, lista, galería y calendario, filtros, relaciones y fórmulas
- **Publicar páginas:** comparte una página (si quieres, con subpáginas) en `/@nombre/pagina`, legible sin cuenta,
  sin JavaScript y, opcionalmente, como página de inicio para visitantes
- **Compartir y comentar:** comparte páginas y bases de datos con personas o grupos (locales, LDAP, SSO): roles Ver,
  Comentar, Editar, las subpáginas heredan el acceso; comentarios discretos en los bloques con «Resuelto»
- **Chats cifrados de extremo a extremo:** chats directos, de grupo y de página con adjuntos, vídeos (streaming,
  subida reanudable), confirmaciones de lectura, estado en línea, respuestas y enlaces @ a páginas; el servidor (y el administrador) solo ve datos cifrados: libsodium, clave de recuperación, números de
  seguridad, varios dispositivos; archivar o eliminar chats (solo para mí o para todos)
- **Llamadas de audio y vídeo:** en el chat directo y como llamada en grupo, con pantalla compartida, imagen en imagen
  y traspaso a otro dispositivo propio – WebRTC a través del nodo integrado Gjallarhorn (por defecto desde 2.6, también
  1:1; si no, directamente entre los dispositivos), cifradas de extremo a extremo y verificadas con las claves del chat,
  sin puerto adicional (TURN opcional por el 443)
- **Notificaciones y push:** campana con actualización en directo; si quieres, al móvil/escritorio por Web Push (cifrado
  de extremo a extremo, también iPhone como app en la pantalla de inicio), ntfy/UnifiedPush o Apple Push, sin contenido
- **Asistente de IA (opcional):** pregunta a tus páginas, resume, sugiere tareas, mejora o traduce texto, con el modelo
  que elijas (p. ej. Ollama en tu propia red). Solo contenido que puedes ver, fuentes enlazadas, solo sugerencias, desactivado por defecto.
  Con nombre, imagen y tono propios; opcionalmente **en el chat solo cuando se la menciona** (@nombre, todo lo demás
  sigue cifrado) y con **búsqueda web** a través de tu propia instancia de SearXNG (fuentes enlazadas), ambas desactivadas por defecto
- **Federación:** conecta servidores Saga: comparte páginas con personas y grupos de allí (también bases de datos,
  subpáginas, subidas, versiones, exportación y presencia), encuentra personas por nombre en la libreta de direcciones
  compartida (cada cuenta puede excluirse), chats directos, de grupo y de página cifrados de extremo a extremo y
  llamadas entre servidores, con solicitudes de mensaje y bloqueo. El contenido se queda con su propietario, cada
  solicitud entre servidores va firmada (Ed25519, HTTP Message Signatures) y un servidor que se comporta mal queda
  contenido (comprobaciones, límites por servidor, registro de auditoría)
- **Copias de seguridad cifradas:** a diario base de datos, archivos y claves en **S3** (MinIO, Garage, Backblaze B2,
  Hetzner, AWS…), una **carpeta** (montaje NAS) o **Nextcloud/WebDAV**, cifradas con [age](https://age-encryption.org)
  y tu clave pública (Saga nunca conoce la privada); retención 7/4/6, verificación, avisos, restauración de prueba y
  restauración incluso sin Saga
- **Copias personales:** cada persona guarda su propio espacio en su propio Nextcloud o WebDAV, con su propia clave:
  formato abierto (ZIP cifrado con Markdown y JSON), restaurable en la propia cuenta
- **Archivos de Nextcloud en las páginas:** vincula tu propio Nextcloud e inserta imágenes, archivos y carpetas como
  bloques; quien ve la página ve también el archivo, sin cuenta de Nextcloud; o tómalo como copia
- **Rápido también con muchos datos:** respuestas comprimidas, árbol de páginas sincronizado solo con cambios, las
  tablas largas solo muestran las filas visibles, búsqueda en el servidor con índice de trigramas, medido con una
  prueba de carga repetible (`tools/perf`)
- **Tareas** con fecha límite, prioridad y repetición
- **Calendarios (CalDAV):** ver y editar Nextcloud, mailcow/SOGo, Radicale, iCloud…
- **Immich:** usa tus propias fotos como imágenes y portadas
- **Cada usuario gestiona su propio espacio:** calendarios, Immich, marcadores, claves de app; todo privado,
  ni los administradores ven el contenido
- **Cuentas:** usuarios locales, registro activable, **LDAP/Active Directory** y **SSO/OIDC**
  (Keycloak, Authentik, Authelia, Zitadel, Entra ID…)
- **Llaves de acceso e inicio de sesión en dos pasos:** llaves de acceso (también sin contraseña), app de
  autenticación (TOTP) y códigos de recuperación; el administrador puede exigir 2FA a administradores o a todos
- **Área de administración en un puerto propio** para usuarios, grupos, servicios e inicio de sesión
- **Fotos de perfil:** imagen propia (recortada, recodificada sin metadatos) o Gravatar: la obtiene y guarda el
  servidor, los navegadores nunca consultan Gravatar; opcionalmente desde SSO/LDAP
- **Español, inglés, alemán, ruso y tailandés:** cada usuario puede elegir su idioma en sus ajustes
  y, en la página de inicio de sesión, incluso antes de entrar
  (ruso y tailandés con traducción automática; se agradecen mejoras de hablantes nativos)
- **[Apps](https://github.com/yggdrasil-sh/saga-apps/blob/main/README.es.md)** (iOS/iPadOS/macOS, Linux/GTK, Android) con la misma
  API, sesión permanente y vinculación con código QR

## Inicio rápido

Necesitas un servidor con Docker y Docker Compose.

```sh
git clone https://github.com/yggdrasil-sh/saga.git
cd saga
cp .env.example .env
nano .env        # rellenar BASE_URL, SECRET_KEY, POSTGRES_PASSWORD (ver los comentarios)
docker compose pull && docker compose up -d
```

**Actualizar:** `git pull && docker compose pull && docker compose up -d`. Antes de cualquier cambio en la base
de datos, Saga crea automáticamente una copia de seguridad. De 1.x a 2.x: antes pon `SAGA_VERSION=2` en el `.env`. La 2.4 actualiza la base de datos (esquema 14; volver a 2.3
solo con la copia automática) y desactiva Gravatar para todas las cuentas; qué tener en cuenta al actualizar desde la 2.3
está en la guía, sección 11 «De 2.3 a 2.4». Para la 2.5 (esquema 35, proxy inverso con WebSocket) hay una [guía de actualización](docs/en/UPGRADE-2.5.md) (en inglés), para la 2.6 (esquema 40, Gjallarhorn activado de fábrica) [UPGRADE-2.6.md](docs/en/UPGRADE-2.6.md) (en inglés). Las novedades están en el
**[registro de cambios](CHANGELOG.md)** (en alemán) y en las
[versiones publicadas](https://github.com/yggdrasil-sh/saga/releases). **Un solo canal hasta la 3.0:** hasta Saga 3.0
solo existe la rama `main`, y cada versión que sale de ella es una beta. Con `SAGA_VERSION=2` (valor por defecto) la
actualización descarga el estado más reciente de `main`: versiones de prueba como `2.5.1-rc.3` y versiones publicadas
como `2.5.0`. Para fijar una versión: `SAGA_VERSION=2.5.0` (exactamente esa), `2.5` (solo versiones 2.5.x) o
`testing-<commit>`, pero solo mientras ninguna versión más nueva haya actualizado ya la base de datos; después, la
única vuelta atrás es la copia de seguridad (guía, sección 11). La rama `testing` está congelada; `SAGA_VERSION=testing`
recibe por ahora lo mismo que `2`; cámbialo a `2` cuando puedas. Las imágenes y archivos
de las páginas no están en la copia de la base de datos: haz copia del volumen `saga-data` o ejecuta
`docker compose exec saga python run.py backup --dateien`.

- **Saga:** `http://<servidor>:8080`; en producción, ponlo detrás de un proxy inverso con HTTPS (con un límite
  de unos 12 MB por petición, ver la guía)
- **Área de administración:** `http://127.0.0.1:8081` en el servidor (por defecto solo accesible en local,
  p. ej. con un túnel SSH: `ssh -L 8081:127.0.0.1:8081 servidor`)
- **Primera cuenta de administración:** `admin`, con la contraseña de `ADMIN_PASSWORD`; si no, aparece una
  generada en `docker compose logs saga`. ¿La has olvidado? `docker compose exec saga python run.py admin-passwort`

Todo lo demás (proxy inverso, usuarios, servicios, LDAP, SSO, calendarios, copias de seguridad,
actualizaciones) está en la **[guía](docs/es/GUIA.md)**.

## Capturas

| | |
|---|---|
| ![Página](docs/bilder/editor-live-hell.webp) | ![Base de datos como tablero](docs/bilder/board.webp) |
| **Páginas** con bloques, listas de verificación, tablas | **Bases de datos** como tabla, tablero, calendario… |
| ![Administración: servicios](docs/screenshots/admin-dienste.png) | ![Administración: SSO](docs/screenshots/admin-sso.png) |
| **Administración:** servicios con acceso por grupos | **Administración:** SSO/OIDC con prueba de conexión |
| ![Tema claro](docs/screenshots/dashboard-hell.png) | ![Ajustes](docs/screenshots/einstellungen.png) |
| Tema claro (sigue al sistema) | Ajustes propios de cada usuario |

## Arquitectura

```
Navegador / apps ──► saga-media (Go)        :8080  entrega adjuntos del chat y vídeos directamente del disco
                          │
                          ▼
                     Saga (Python, FastAPI)         panel, páginas, API (dentro del contenedor en 127.0.0.1:8079)
                     Área de administración  :8081  inicio de sesión propio, solo admins
                          │
                          ├── PostgreSQL     cuentas, páginas, tareas, ajustes
                          ├── /data          imágenes y archivos de las páginas
                          └── opcional: LDAP/AD, proveedor OIDC, SearXNG, CalDAV, Immich
```

## Seguridad en resumen

- Contraseñas con scrypt, los intentos fallidos solo frenan la dirección atacante (nadie puede bloquear a otros),
  protección CSRF, Content Security Policy estricta
- Los nombres de inicio de sesión quedan privados: los demás ven el nombre visible, el nombre público o un handle
- Credenciales de calendarios, Immich, LDAP y SSO cifradas en la base de datos (clave: `SECRET_KEY`)
- Copias de seguridad cifradas con claves públicas (age): el servidor nunca tiene la clave privada
- Datos de usuarios estrictamente separados, con pruebas automáticas (`tests/isolation.py`)
- Direcciones internas (red local) para calendarios/Immich solo con permiso del administrador (protección SSRF)
- Bloquear una cuenta cierra al instante todas sus sesiones e inicios de sesión de apps

¿Has encontrado una vulnerabilidad? Por favor, no abras un issue público: infórmala a través de
[Security Advisories](https://github.com/yggdrasil-sh/saga/security/advisories/new).

## Desarrollo y pruebas

Las pruebas se ejecutan contra un stack real con PostgreSQL, Radicale (CalDAV), un OpenLDAP de prueba y un
proveedor OIDC de prueba:

```sh
SAGA_SSH=root@dockerhost tools/test-stack.sh
```

Capturas para esta página: `SAGA_SSH=… SAGA_SCRIPT=screens-remote.sh tools/test-stack.sh`.

## Licencia

[GNU AGPL-3.0](LICENSE): puedes usar, modificar y compartir Saga libremente; si ofreces una versión modificada
como servicio a otras personas, también tienes que publicar su código fuente. Los componentes de Editor.js
incluidos tienen sus propias licencias (`static/vendor/editorjs/licenses`). Fórmulas con
[KaTeX](https://katex.org) (MIT, `static/vendor/katex/LICENSE`), diagramas con [Mermaid](https://mermaid.js.org)
(MIT, `static/vendor/mermaid/LICENSE`). El próximo editor incluye [Tiptap](https://tiptap.dev),
[ProseMirror](https://prosemirror.net) y [Yjs](https://yjs.dev) (todos MIT, `static/vendor/tiptap/licenses`,
compilados de forma reproducible desde `tools/vendor-tiptap`). Iconos de servicios de
[selfh.st/icons](https://selfh.st/icons). La galería de portadas (`static/covers`) contiene obras de
dominio público de [The Met Open Access](https://www.metmuseum.org/about-the-met/policies-and-documents/open-access) (CC0 1.0).

La voz local de reserva para los Echo Dots (Piper, GPL-3.0 con espeak-ng; la voz es CC0 y se descarga bajo demanda) figura en [NOTICE](NOTICE).
