# Changelog

Todos los cambios relevantes de este proyecto se documentan aquí.

El formato sigue [Keep a Changelog](https://keepachangelog.com/es-ES/1.1.0/) y el proyecto usa
[versionado semántico](https://semver.org/lang/es/). La versión es común a `api`, `webui` y `docker`.

## [Unreleased]

Resumen de lo integrado en `develop` desde `v0.7.2`; se publicará como `v1.1.0`.

### Añadido

- Exportar e importar ECOE completas y clonar ECOE y estaciones.
- Exportar e importar planificadores en Excel, acotado a la ECOE, atómico y validado.
- Resultados e informes: rutas de resultados sin error 500, informes seguros y trabajos que terminan marcados.
- Configuración de Redis con usuario, contraseña y TLS.
- Nombre de la organización en la configuración de la ECOE.
- Directorio de estado del cronómetro configurable.
- `AGENTS.md` con las reglas del repo.

### Cambiado

- Python 3.15 e imagen Docker sin root; dependencias y `poetry.lock` regenerados.
- El nombre de la ECOE es único dentro de la organización (crear, renombrar, clonar, importar).
- Pasar a borrador o archivar una ECOE comprueba los cronómetros activos desde un único sitio; un cronómetro
  inaccesible o que responde mal se trata como no recuperable.
- La comprobación del token ya no bloquea mucho tiempo y las llamadas al cronómetro tienen timeout.
- Los trabajos y informes de una ECOE solo son visibles con el permiso adecuado.
- CI: la imagen se publica según el tag (`:develop`, `:X.Y.Z-rc.N` y `:uat`, `:X.Y.Z` y `:latest`) y los PR ejecutan flake8 y pytest.
  Ver [RELEASING.md](RELEASING.md).

### Corregido

- Error al poner la ECOE en «Borrador» con cronómetros activos (#109).
- Pausa del cronómetro mal recuperada.
- Permisos de lectura de `OrganizationResource`.
- No se sobrescriben los planificadores existentes al importar.
- Usuario y contraseña de Redis codificados para la URL.

### Eliminado

- Workflow `dev-uat-pr.yml`; `master` y `uat` dejan de publicar imágenes.

[Unreleased]: https://github.com/openECOE/openECOE-API/compare/v0.7.2...HEAD
