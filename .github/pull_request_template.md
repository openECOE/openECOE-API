## Qué y por qué

<!-- Qué cambia este PR y qué problema resuelve. Enlaza la issue si la hay (Fixes #N). -->

## Cómo se ha probado

<!-- Comandos ejecutados (p. ej. `poetry run pytest tests`) y comprobaciones manuales. -->

## Checklist

- [ ] Hay tests nuevos o actualizados que cubren el cambio
- [ ] `flake8` y `pytest` pasan en local
- [ ] No incluye secretos ni credenciales (la configuración va por variables de entorno, `make env` crea tu `.env`)
- [ ] Es un único PR para una única funcionalidad (y para este repo)
- [ ] Si cambia el contrato de la API o hay un cambio de modelo, trae su migración y el cambio equivalente en el otro repo
- [ ] PR relacionados en otros repos enlazados:
