PY := backend/.venv/bin
PORT ?= 8000
export FXHEDGE_DATABASE_URL ?= sqlite:///$(CURDIR)/fxhedge.db

.PHONY: help install test lint seed run dev-api dev-ui verify replay rebuild clean

help: ## Liste les commandes
	@grep -E '^[a-z-]+:.*##' $(MAKEFILE_LIST) | awk -F ':.*## ' '{printf "  %-10s %s\n", $$1, $$2}'

install: ## Installe les dépendances Python et Node
	python3 -m venv backend/.venv
	$(PY)/pip install -q --upgrade pip
	$(PY)/pip install -q -e "backend[dev]"
	cd frontend && npm install --no-audit --no-fund

test: ## Lance les tests du backend
	cd backend && .venv/bin/pytest -q

lint: ## Vérifie le style Python et les types TypeScript
	cd backend && .venv/bin/ruff check .
	cd frontend && npx tsc --noEmit

seed: ## Charge le jeu de démonstration (seulement si le journal est vide)
	cd backend && .venv/bin/python -m fxhedge.cli seed

run: ## Construit l'interface et sert le tout sur http://127.0.0.1:8000 (PORT=... pour changer)
	cd frontend && npm run build
	cd backend && FXHEDGE_STATIC_DIR=$(CURDIR)/frontend/dist \
		.venv/bin/uvicorn fxhedge.api:app_factory --factory --host 127.0.0.1 --port $(PORT)

dev-api: ## API seule, avec rechargement à chaud
	cd backend && .venv/bin/uvicorn fxhedge.api:app_factory --factory --reload --port 8000

dev-ui: ## Interface seule, avec rechargement à chaud (http://127.0.0.1:5173)
	cd frontend && npm run dev

verify: ## Vérifie la chaîne de hachage du journal
	cd backend && .venv/bin/python -m fxhedge.cli verify

replay: ## Rejoue le journal et compare à l'état en service
	cd backend && .venv/bin/python -m fxhedge.cli replay

rebuild: ## Reconstruit l'état depuis le journal
	cd backend && .venv/bin/python -m fxhedge.cli rebuild

clean: ## Supprime la base locale et l'interface construite
	rm -f fxhedge.db
	rm -rf frontend/dist
