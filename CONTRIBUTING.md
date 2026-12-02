# Configuración del entorno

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
