# Publicar una versión

Las versiones de openECOE se **preparan y publican desde [openECOE/openECOE-release](https://github.com/openECOE/openECOE-release)**;
consulta su `RELEASING.md`. La versión es **común** a los tres repos (`openECOE-API`, `openECOE-WebUI-ng` y `openECOE-release`).
En este repo no se etiqueta a mano.

## Qué hace este repo al recibir un tag

| Evento | Resultado |
|---|---|
| `push` a `main` (o `develop` durante la transición) | publica `openecoe/api:develop` y `:sha-<7>` |
| tag `vX.Y.Z-rc.N` (candidata) | compila y publica `:X.Y.Z-rc.N` y mueve `:uat`; después lanza la one-for-all en `openECOE-release` |
| tag `vX.Y.Z` (final) | **no compila ni publica nada**: el workflow termina en verde indicando que la versión final la publica `openECOE-release` |
| `pull_request` | nada (solo lint, tests y validación del título) |

La versión final la crea el workflow «Publicar versión» de `openECOE-release`, que **retiqueta por digest** las imágenes de la
candidata validada como `:X.Y.Z` y `:latest`, sin recompilar: producción ejecuta exactamente lo que UAT validó.

Cada imagen lleva `org.opencontainers.image.version` y `org.opencontainers.image.revision`, y la variable de entorno
`OPENECOE_VERSION`, con la versión que sale del tag (`develop` en las compilaciones de `main`).

Un tag que no encaje con `vX.Y.Z` o `vX.Y.Z-rc.N` hace fallar el workflow sin publicar nada.
