.PHONY: env
# Crea .env desde .env.example con valores aleatorios; si ya existe, no lo toca.
# OPENECOE_DB_PASSWORD y MYSQL_PASSWORD reciben el mismo valor.
env:
	@if [ -e .env ]; then echo ".env ya existe: no se modifica"; else \
	  db=$$(openssl rand -hex 24); \
	  while IFS= read -r l; do case "$$l" in \
	    OPENECOE_DB_PASSWORD=cambiar-esto|MYSQL_PASSWORD=cambiar-esto) echo "$${l%%=*}=$$db";; \
	    *=cambiar-esto) echo "$${l%%=*}=$$(openssl rand -hex 24)";; \
	    *) echo "$$l";; esac; done < .env.example > .env; \
	  chmod 600 .env; echo ".env creado con valores aleatorios"; fi
	@# environments/dev.env y test.env (VS Code) desde sus .example, con la misma contraseña de BD que .env
	@for f in dev test; do \
	  if [ -e environments/$$f.env ]; then echo "environments/$$f.env ya existe: no se modifica"; else \
	    pw=$$(sed -n 's/^OPENECOE_DB_PASSWORD=//p' .env); \
	    sed "s/^OPENECOE_DB_PASSWORD = .*/OPENECOE_DB_PASSWORD = $$pw/" environments/$$f.env.example > environments/$$f.env; \
	    chmod 600 environments/$$f.env; echo "environments/$$f.env creado"; fi; \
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