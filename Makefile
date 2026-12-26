.PHONY: install db migrate dev test lint format

PORT ?= 8000

install:
	poetry install

db:
	docker compose up -d --wait db

migrate: db
	poetry run python manage.py migrate

dev: migrate
	DJANGO_DEBUG=1 poetry run python manage.py runserver $(PORT)

test: db
	poetry run pytest

lint:
	poetry run ruff check .
	poetry run ruff format --check .

format:
	poetry run ruff check --fix .
	poetry run ruff format .
