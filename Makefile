.PHONY: up dev down check test integration smoke evaluate infra infra-lock deps api worker

up:
	mkdir -p .data/ollama .data/postgres
	docker compose up --build --wait

dev:
	mkdir -p .data/ollama .data/postgres
	docker compose -f docker-compose.yml -f compose.dev.yml up --build --wait

deps:
	mkdir -p .data/ollama .data/postgres
	docker compose -f docker-compose.yml -f compose.host.yml up --wait db mailhog ollama

api:
	uv run --locked uvicorn mail_router.main:create_app --factory --reload --reload-dir src --no-proxy-headers --no-access-log

worker:
	uv run --locked python -m mail_router.worker

down:
	docker compose down

check:
	uv lock --check
	uv run --locked ruff check
	uv run --locked ruff format --check
	uv run --locked mypy
	docker compose config -q
	docker compose -f docker-compose.yml -f compose.dev.yml config -q
	docker compose -f docker-compose.yml -f compose.host.yml config -q
	sh -n ollama/entrypoint.sh

test:
	uv run --locked pytest -q -m 'not integration'

integration:
	@test -n "$$TEST_DATABASE_URL" || (echo 'Set TEST_DATABASE_URL first' && exit 1)
	uv run --locked pytest -q --cov --cov-report=term-missing --cov-fail-under=80

smoke:
	uv run --locked python scripts/smoke.py

evaluate:
	docker compose exec -T worker python - < scripts/evaluate.py

infra:
	tofu -chdir=infra/opentofu fmt -check
	tofu -chdir=infra/opentofu init -input=false -backend=false -lockfile=readonly
	tofu -chdir=infra/opentofu validate
	tofu -chdir=infra/opentofu test

infra-lock:
	tofu -chdir=infra/opentofu init -input=false -backend=false
	tofu -chdir=infra/opentofu providers lock \
		-platform=linux_amd64 -platform=linux_arm64 \
		-platform=darwin_amd64 -platform=darwin_arm64
