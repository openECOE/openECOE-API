# openECOE-API
## How to contribute

If you want to contribute, you can [read the contributing guide](CONTRIBUTING.md).

## License
Copyright (c) 2019 Universidad Miguel Hernandez de Elche

This program is free software: you can redistribute it and/or modify it under the terms of the GNU General Public License as published by the Free Software Foundation, either version 3 of the License, or (at your option) any later version.

This program is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY; without even the implied warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the GNU General Public License for more details. You should have received a copy of the GNU General Public License along with this program. If not, see <http://www.gnu.org/licenses/>.

## Requisitos y ejecución
* Python 3.15 (funciona desde la 3.12) y [Poetry](https://python-poetry.org/) 2: `poetry install --with dev`.
* MySQL 8 y Redis (o Valkey).
* Informes PDF con [WeasyPrint](https://weasyprint.org/): necesita Pango (en Debian/Ubuntu, `libpango-1.0-0`,
  `libpangoft2-1.0-0` y `libharfbuzz-subset0`).
* `flask_potion/` es una copia mantenida de Flask-Potion 0.16 (abandonada); ver [flask_potion/README.md](flask_potion/README.md).

La imagen Docker (`openecoe/api`, Python 3.15 sobre Debian 13, sin root) tiene tres procesos, cada uno con su comando:

| Proceso | Comando |
|---|---|
| API (por defecto, 0.0.0.0:5000) | `gunicorn -c configs/gunicorn_conf.py openecoe-api:app` |
| Cronómetro (un solo proceso) | `gunicorn -c configs/gunicorn_conf.py -w 1 --threads 100 openecoe-chrono:app` |
| Trabajos en segundo plano | `flask rq worker` |

Antes del API: `.docker/deploy/alembic.sh` (migraciones) y `.docker/deploy/first-run.sh` (organización y usuario
inicial). La imagen `openecoe/one-for-all` (repositorio [openECOE-release](https://github.com/openECOE/openECOE-release)) los lanza todos
juntos con nginx delante.

## Informes PDF: plantillas sin recursos externos
Norma de [ADR 0001](docs/adr/0001-informes-sin-recursos-externos.md): las plantillas de informe solo pueden usar **imágenes incrustadas**
(`data:`). Al generar el PDF, `file://` y cualquier recurso de red (`http://`, `https://`…) están **bloqueados**, salvo los hosts `https`
de `OPENECOE_REPORT_ALLOWED_HOSTS` (sin redirecciones). Un recurso bloqueado se omite, se registra un aviso en el log y el PDF se genera igualmente.
La plantilla Jinja se ejecuta en un entorno aislado (sandbox) con autoescape de HTML: no puede acceder a atributos internos de Python.

## Contraseñas y claves de los ficheros compose
Los ficheros `docker-compose.yml` y `.docker/docker-compose.*.yml` no traen contraseñas: las leen de un `.env` en la raíz del repositorio
(`PASSWORD`, `OPENECOE_SECRET`, `OPENECOE_DB_PASSWORD`, `MYSQL_PASSWORD` y `MYSQL_ROOT_PASSWORD`) y, si faltan, compose falla indicando cuál.

* `make env` crea `.env` desde [.env.example](.env.example) con valores aleatorios (si `.env` ya existe, no lo toca), o bien
  `cp .env.example .env` y sustituye cada `cambiar-esto` por un valor propio.
* `make env` también genera `environments/dev.env` y `environments/test.env` (desde sus `.example`) para depurar con VS Code, con la misma contraseña de base de datos.
* `OPENECOE_DB_PASSWORD` y `MYSQL_PASSWORD` deben ser la misma contraseña.
* **No uses nunca un valor de ejemplo** y no subas el `.env` al repositorio (ya está en `.gitignore`).
* Si ya desplegaste con el ejemplo anterior, el administrador inicial tiene la contraseña de ejemplo y la clave de sesión y las contraseñas de
  MySQL también son públicas: cambia la contraseña del administrador, `OPENECOE_SECRET` y las contraseñas de MySQL.

## Variables de entorno
### Variables de entorno para la conexión con la base de datos
* OPENECOE_DB_HOST: Dirección del servidor de la base de datos
* OPENECOE_DB_PORT: Puerto del servidor de la base de datos
* OPENECOE_DB_USER: Usuario de la base de datos
* OPENECOE_DB_PASSWORD: Contraseña del usuario de la base de datos
* OPENECOE_DB_NAME: Nombre de la base de datos
* OPENECOE_DB_PARAMS: Parámetros de la conexión, en la URL (por ejemplo, `?ssl_ca=/app/api/certs/global-bundle.pem` para RDS con TLS)

### Variables de entorno para la conexión con el servidor de Redis
* OPENECOE_REDIS_HOST: Dirección del servidor de Redis
* OPENECOE_REDIS_PORT: Puerto del servidor de Redis
* OPENECOE_REDIS_USER: Usuario del servidor de Redis
* OPENECOE_REDIS_PASSWORD: Contraseña del servidor de Redis
* OPENECOE_REDIS_DB: Base de datos de servidor de Redis
* OPENECOE_REDIS_TLS: Si se activa, se activa el protocolo TLS (True o False)

### Variables de entorno adicionales
* OPENECOE_SECRET: Clave para firmar las cookies de sesión. Obligatoria en producción (el valor por defecto es público)
* OPENECOE_CHRONO_URL: URL interna del cronómetro (por defecto, `http://localhost:5001`)
* OPENECOE_CHRONO_TIMEOUT: Segundos máximos de espera de lectura en las llamadas de la API al cronómetro (por defecto, 10; la conexión espera 3). Si se supera, la API responde 504 «El cronómetro no responde». Si el cronómetro no responde a tiempo, las operaciones sobre el cronómetro devuelven 504, pero publicar, pasar a borrador y archivar una ECOE siguen siendo posibles (se considera cronómetro inaccesible) para poder reiniciarlo
* OPENECOE_ARCHIVE_DIR: Directorio de los ficheros que generan los trabajos (exportaciones, informes). Por defecto, `archive` junto al código; en la imagen, `/tmp/openecoe-archive`
* OPENECOE_IMPORT_MAX_BYTES: Tamaño máximo, en bytes, de los Excel de importación (planificadores). Por defecto, 5 MB (5242880); si se supera, la API responde 400
* OPENECOE_IMPORT_MAX_UNCOMPRESSED_BYTES: Tamaño máximo, en bytes, del contenido descomprimido de un Excel de importación (por defecto, 50 MB). Protege frente a ficheros que se expanden mucho al abrirse; si se supera, la API responde 400
* OPENECOE_IMPORT_MAX_ROWS: Número máximo de filas de un Excel de importación (por defecto, 20000); si se supera, la API responde 400
* OPENECOE_REPORT_ALLOWED_HOSTS: Lista, separada por comas, de hosts `https` desde los que una plantilla de informe puede cargar recursos (por ejemplo, un logo corporativo). Vacía por defecto
* OPENECOE_CHRONO_DIR: Directorio donde el cronómetro guarda su estado (configuración de cada ECOE y estado de rondas y cronómetros) para recuperarlo al arrancar. Por defecto, `/tmp`; para no perderlo al reiniciar, tiene que ser persistente (por ejemplo, un EFS)
* WEB_CONCURRENCY, GUNICORN_THREADS: Procesos e hilos por proceso de gunicorn (por defecto, 2 procesos por núcleo y 4 hilos)
* BCRYPT_LOG_ROUNDS: Número de rondas de encriptación de la contraseña
* DEBUG: Si se activa, se mostrarán los errores en la consola
* TESTING: Si se activa, se mostrarán los errores en la consola
* LOG_TO_STDOUT:  Si se activa, se mostrarán los errores en la consola STDOUT
* SQLALCHEMY_TRACK_MODIFICATIONS: Si se activa, se realiza seguimiento de las modificaciones de SQLAlchemy
* API_AUTH: Si se activa, se activa la autenticación de la API
* SQLALCHEMY_ECHO:  Si se activa, se mostrarán información de todas las consultas de SQLAlchemy en la consola


