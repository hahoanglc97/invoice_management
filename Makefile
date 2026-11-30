.PHONY: build start stop migrate owner logs health
build:
	docker compose build

start:
	docker compose up -d --wait

stop:
	docker compose stop

migrate:
	docker compose run --rm -e POSTGRES_PASSWORD api alembic upgrade head

owner:
	docker compose run --rm -e POSTGRES_PASSWORD api python -m app.owner "$(USER_NAME)"

logs:
	docker compose logs -f

health:
	./scripts/healthcheck.sh
