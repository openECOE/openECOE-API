# AGENTS.md — openECOE-API

API REST de openECOE (Universidad Miguel Hernández de Elche): gestión de ECOE
(exámenes clínicos objetivos estructurados). Backend Flask + Flask-Potion + SQLAlchemy.

## Stack

- Python **>=3.12** (la imagen usa 3.15 sobre Debian 13), gestionado con **Poetry** (`pyproject.toml`, `poetry.lock`).
- Flask, Flask-Potion (API REST), SQLAlchemy + Alembic (`migrations/`), MySQL/MariaDB, Redis (trabajos en segundo plano).
- Punto de entrada de la API: `openecoe-api.py`. Servicio de cronómetro aparte: `openecoe-chrono.py` y `chrono/`.

## Estructura

- `app/api/`: recursos REST (uno por entidad: `ecoe.py`, `station.py`, `student.py`, …). Base común en `_mainresource.py`.
- `app/model/`: modelos SQLAlchemy (un fichero por entidad).
- `app/auth/`: autenticación y tokens.
- `app/jobs/`: trabajos en segundo plano (Redis).
- `app/shared/`, `app/statistics/`, `app/status/`: utilidades, estadísticas y estado.
- `configs/`: configuración por entorno (`TestConfig` en tests).
- `migrations/`: migraciones Alembic. Todo cambio de modelo debe traer su migración.
- `tests/`: pytest (`tests/conftest.py`, `tests/app/api/`).

## Comandos

```
poetry install
poetry run flake8 . --count --select=E9,F63,F7,F82 --ignore=F821 --show-source --statistics   # lo que exige el CI
poetry run pytest tests                                                                          # requiere MySQL y Redis y Python >=3.12
```

Los tests usan una base de datos MySQL real y Redis: levantarlos con
`make db` (docker compose en `.docker/docker-compose.persistence.yml`) y las variables
`OPENECOE_DB_*` / `OPENECOE_REDIS_*` descritas en el `README.md`.

## Reglas de código

- Estilo: flake8 con la configuración de `.flake8` (líneas hasta 127) e isort (`.isort.cfg`). No reformatear ficheros que no se tocan.
- Un recurso nuevo = modelo en `app/model/`, recurso en `app/api/`, registro en `app/api/__init__.py`, migración y test en `tests/app/api/`.
- No cambiar el contrato de la API (rutas, campos, códigos) sin avisarlo: lo consume `openECOE-WebUI-ng`. Si cambia, hay que reflejarlo en el front en el mismo change.
- No introducir secretos ni credenciales; la configuración va por variables de entorno.
- Mensajes de usuario y documentación en español. Decir «estudiante/estudiantado», no «alumno/alumnado» (el modelo ya usa `Student`).

## Git y CI

- Ramas: `master` (estable), `develop`, `uat`. Las features salen de `master` salvo indicación contraria.
- Mensajes de commit en español, concisos, en imperativo.
- El CI (`.github/workflows/openecoe-api.yml`) hace lint con flake8 y construye/publica la imagen Docker `openecoe/api`.
