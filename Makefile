.PHONY: env
# Crea .env desde .env.example con valores aleatorios; si ya existe, no lo toca.
# OPENECOE_DB_PASSWORD y MYSQL_PASSWORD reciben el mismo valor.
env:
	@# Permisos 600 desde el principio (umask); se escribe en .new y solo se renombra si todo es correcto.
	@set -e; umask 077; \
	trap 'rm -f .env.new environments/dev.env.new environments/test.env.new' EXIT; \
	if [ -e .env ]; then echo ".env ya existe: no se modifica"; else \
	  db=$$(openssl rand -hex 24); \
	  while IFS= read -r l; do case "$$l" in \
	    OPENECOE_DB_PASSWORD=cambiar-esto|MYSQL_PASSWORD=cambiar-esto) echo "$${l%%=*}=$$db";; \
	    *=cambiar-esto) echo "$${l%%=*}=$$(openssl rand -hex 24)";; \
	    *) echo "$$l";; esac; done < .env.example > .env.new; \
	  if grep -qE '^[A-Za-z_]+=(cambiar-esto)?$$' .env.new; then \
	    echo "ERROR: sin valor generado para: $$(grep -E '^[A-Za-z_]+=(cambiar-esto)?$$' .env.new | cut -d= -f1 | tr '\n' ' ')" >&2; exit 1; fi; \
	  chmod 600 .env.new; mv .env.new .env; echo ".env creado con valores aleatorios"; fi; \
	for f in dev test; do \
	  if [ -e environments/$$f.env ]; then echo "environments/$$f.env ya existe: no se modifica"; else \
	    pw=$$(sed -n 's/^OPENECOE_DB_PASSWORD=//p' .env); \
	    if [ -z "$$pw" ] || [ "$$pw" = cambiar-esto ]; then \
	      echo "ERROR: .env no tiene un OPENECOE_DB_PASSWORD válido: no se genera environments/$$f.env" >&2; exit 1; fi; \
	    sed "s/^OPENECOE_DB_PASSWORD = .*/OPENECOE_DB_PASSWORD = $$pw/" environments/$$f.env.example > environments/$$f.env.new; \
	    if grep -q cambiar-esto environments/$$f.env.new; then \
	      echo "ERROR: queda un cambiar-esto en environments/$$f.env: $$(grep cambiar-esto environments/$$f.env.new | cut -d' ' -f1)" >&2; exit 1; fi; \
	    chmod 600 environments/$$f.env.new; mv environments/$$f.env.new environments/$$f.env; echo "environments/$$f.env creado"; fi; \
	done
build:
	docker compose up --build -d --remove-orphans
up:
	docker compose up -d
down:
	docker compose down
show_logs:
	docker compose logs
db: env
	docker compose --env-file .env -p openecoe-persistence -f .docker/docker-compose.persistence.yml up --build -d --remove-orphans 
db_down:
	docker compose -p openecoe-persistence -f .docker/docker-compose.persistence.yml down 
prod: env
	docker compose --env-file .env -p openecoe-prod -f .docker/docker-compose.prod.yml up --build -d --remove-orphans 
prod_down:
	docker compose -p openecoe-prod -f .docker/docker-compose.prod.yml down 