# Publicar una versión

La versión es **común a los tres repos** (`openECOE-API`, `openECOE-WebUI-ng` y `docker`): se usa el mismo número en todos.
La próxima es `v1.1.0`. Las imágenes se publican en Docker Hub (`openecoe/api`, `openecoe/webui`, `openecoe/one-for-all`).

| Evento | Etiquetas publicadas |
|---|---|
| `push` a `main` (o `develop` durante la transición) | `:develop` y `:sha-<7>` |
| tag `vX.Y.Z-rc.N` | `:X.Y.Z-rc.N` y `:uat` |
| tag `vX.Y.Z` | `:X.Y.Z` y `:latest` |
| `pull_request` | nada (solo lint y tests) |

Un tag que no encaje con `vX.Y.Z` o `vX.Y.Z-rc.N` hace fallar el workflow sin publicar nada.

## 1. Candidata a UAT

Con `main` en el commit que se quiere validar, en **cada uno de los tres repos**:

```bash
git checkout main && git pull
git tag -a v1.1.0-rc.1 -m "v1.1.0-rc.1"
git push origin v1.1.0-rc.1
```

Comprueba que los workflows terminan en verde y que existen `openecoe/api:1.1.0-rc.1` y `:uat` (y lo mismo en `webui` y
`one-for-all`; esta última espera a que estén las otras dos). UAT recoge `:uat`. Si hay que corregir algo, se integra en `main`
y se crea `v1.1.0-rc.2`.

## 2. Publicación en producción

Cuando la candidata está validada, se etiqueta **el mismo commit** sin sufijo, en los tres repos:

```bash
git tag -a v1.1.0 -m "v1.1.0" v1.1.0-rc.1^{}
git push origin v1.1.0
```

Se publican `:1.1.0` y `:latest`, que es lo que recoge producción. Después actualiza `CHANGELOG.md` (mueve `[Unreleased]` a
`[1.1.0]` con la fecha).

## 3. Corrección urgente

Si `main` ya lleva cambios que no deben ir a producción, parte del tag publicado:

```bash
git checkout -b release/1.1 v1.1.0
# aplica la corrección (git cherry-pick <commit de main> o un commit nuevo)
git push origin release/1.1
git tag -a v1.1.1-rc.1 -m "v1.1.1-rc.1" && git push origin v1.1.1-rc.1   # UAT
git tag -a v1.1.1 -m "v1.1.1" && git push origin v1.1.1                  # producción
```

La corrección debe integrarse también en `main` mediante un PR. Repite en los repos afectados y, para mantener la versión común,
etiqueta los otros con el mismo número.
