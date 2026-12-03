# Guía de contribución

Gracias por querer contribuir a openECOE-API. Este documento explica el flujo de trabajo y, a continuación, cómo preparar el entorno.

## Flujo de trabajo

1. Si el cambio es grande, **abre antes una issue** para comentarlo.
2. Haz un **fork** del repositorio y crea tu rama **desde `main`** (`git checkout -b feature/mi-cambio main`).
3. Escribe el cambio con sus **tests** (`poetry run pytest tests`) y comprueba el lint (ver [Tests y lint en local](#tests-y-lint-en-local)).
4. Abre un **PR contra `main`**. **Un PR por funcionalidad y por repo**; si el cambio toca también `openECOE-WebUI-ng` u `openECOE-release`,
   abre un PR en cada uno y enlaza el del otro repo.
5. **No incluyas secretos ni credenciales**: la configuración va por variables de entorno (`make env` crea tu `.env`; ver [Montar Bases de Datos](#montar-bases-de-datos)).
6. Rellena la plantilla del PR. La CI (flake8 y pytest) debe estar en verde.

> **Transición:** hasta que `master` pase a llamarse `main`, abre los PR contra `develop`.

Las versiones y las imágenes se publican por tags; ver [RELEASING.md](RELEASING.md).

## Título del PR y commits

Solo se fusiona con **squash**: el **título del PR** pasa a ser el mensaje del commit en `main`, y de él salen el changelog y
la versión. Debe seguir [Conventional Commits](https://www.conventionalcommits.org/es/v1.0.0/), y un workflow lo valida:

```text
tipo(ámbito opcional): descripción en español
```

| Tipo | Uso | Efecto en la versión |
|---|---|---|
| `feat` | funcionalidad nueva | sube la menor (1.1.0 → 1.2.0) |
| `fix` | corrección de un error | sube el parche (1.1.0 → 1.1.1) |
| `perf` | mejora de rendimiento | sube el parche |
| `refactor`, `docs`, `test`, `build`, `ci`, `chore`, `revert` | sin cambio de comportamiento | no suben versión por sí solos |

Un cambio incompatible se marca con `!` tras el tipo o el ámbito (`feat(api)!: ...`) y sube la mayor.

Ejemplos:

- `feat(planificador): elegir el orden de la autoasignación`
- `fix(resultados): no fallar al exportar una ECOE sin estudiantes`
- `docs: explicar cómo firmar los commits`

Los commits intermedios del PR pueden tener cualquier mensaje, pero cada uno debe llevar la firma DCO.

## Firma DCO

Todos los commits deben llevar la línea `Signed-off-by: Nombre <correo>`; una app lo comprueba en cada PR. Se añade con:

```bash
git commit -s -m "mensaje"
```

Con ello certificas el [Developer Certificate of Origin](https://developercertificate.org/): que tienes derecho a aportar ese
código bajo la licencia del proyecto (GPL-3.0). No hay CLA ni cesión de derechos: cada autor conserva su copyright.

Para firmar commits ya hechos (por ejemplo, los de tu rama respecto a `main`):

```bash
git rebase --signoff main
git push --force-with-lease
```

## Un PR por funcionalidad

Cada PR contiene una sola funcionalidad o corrección y afecta a un solo repo, porque es una única entrada del changelog.
Si el cambio toca varios repos, abre un PR en cada uno y enlázalos.

## Tests y lint en local

```bash
poetry install --with dev
poetry run flake8 . --count --select=E9,F63,F7,F82 --ignore=F821 --show-source --statistics
poetry run pytest tests
```

Los tests necesitan MySQL y Redis (ver [Montar Bases de Datos](#montar-bases-de-datos)). `TestConfig` añade `_test` al nombre de la
base de `SQLALCHEMY_DATABASE_URI`, así que crea esa base de datos de pruebas. La imagen se construye con `docker build -t openecoe/api:dev .`.

## Configuración del entorno

## Requisitos
- [Visual Studio Code](https://code.visualstudio.com/)
- [Dev Containers](https://marketplace.visualstudio.com/items?itemName=ms-vscode-remote.remote-containers)
- [Docker Desktop](https://www.docker.com/products/docker-desktop/)

## Instalación

Para usarlo, primero se debe abrir el proyecto y abrir el contendor utilizando el comando de Visual Studio Code `Dev Containers: Reopen in Container`

> Si es la primera vez que se abre tardará más ya que se está creando el contenedor

Al arrancar el dev container se ejecuta automáticamente Poetry para preparar el entorno:

- Se configura Poetry para crear el entorno virtual dentro del proyecto (`.venv`)
- Se instalan automáticamente las dependencias (las de la aplicación y el grupo `dev`) sin instalar el proyecto como paquete (`--no-root`)
- El intérprete de Python de VS Code queda apuntando a `${workspaceFolder}/.venv/bin/python`

Si necesitas volver a instalar dependencias manualmente, puedes ejecutar:

```bash
poetry install --with dev
```

## Montar Bases de Datos

El proyecto requiere dos bases de datos, una de MySql y Redis. Para utilizarlas se va a lanzar estas dos en sus respectivos contenedores.

Para esto, se hace uso de la herramienta Docker Compose con el archivo [docker-compose.yml](./docker-compose.yml).

Antes hay que definir las contraseñas y claves en un `.env` en la raíz (los ficheros compose no traen valores):

```bash
make env                    # crea .env con valores aleatorios; si ya existe, no lo toca
# o bien: cp .env.example .env  y sustituir cada "cambiar-esto" por un valor propio
```

> No uses nunca un valor de ejemplo ni subas el `.env` al repositorio. `OPENECOE_DB_PASSWORD` y `MYSQL_PASSWORD` deben coincidir.
> Quien desplegó con el ejemplo anterior debe cambiar la contraseña del administrador, `OPENECOE_SECRET` y las contraseñas de MySQL.
> `make env` también genera `environments/dev.env` y `environments/test.env` (ignorados por git), que usa VS Code para depurar.
> El devcontainer también lee ese `.env`: ejecuta `make env` antes de abrirlo.

Desde fuera del contenedor abrir una terminal y ejecutar el comando desde la ruta base del proyecto

```bash
docker compose up
```

> Este comando creará tres contenedores, el contendor `api-1` no se usará y se podrá parar

## Lanzar API en modo desarrollo

Desde la pestaña de Visual Studio Code `Run and Debug (CTRL + Shift + D)` se lanzarán los tres componentes de la API (API, Chrono, Worker para Redis):
- Launch openECOE API
- Launch openECOE Chrono (Gunicorn)
- Launch worker

> Por defecto se lanzarán en los puertos 5000 (API) y 5001 (Chrono) 

Desde esta parte también se harán los lanzamientas para las migraciones de la base de datos.

## Construir imágenes de la API

Hay que tener en cuenta que por defecto el comando `docker compose up`, si no tienes descargada la imágen de la API la descargará de [Docker Hub](https://hub.docker.com/r/openecoe/api/tags).

En el caso de haber realizado cambios y querer tener estos actualizados en el contenedor habrá que construir la imágen de la API utilizando el script [build.sh](.docker/build.sh) o bien utilizando el comando manualmente:

```docker
docker build -t "openecoe/api:<NOMBRE_TAG>" .
```

> Es importante tener en cuenta el tag, ya que en [docker-compose.yml](./docker-compose.yml) se especifica que se va a usar el tag `latest`
