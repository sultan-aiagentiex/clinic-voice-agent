.PHONY: setup run test clean docker-build

PYTHON := python
VENV := .venv
BIN := $(VENV)/bin

# Detect Windows
ifeq ($(OS),Windows_NT)
    BIN := $(VENV)/Scripts
endif

setup:
	$(PYTHON) -m venv $(VENV)
	$(BIN)/pip install --upgrade pip
	$(BIN)/pip install -r requirements.txt

run:
	$(BIN)/uvicorn app.main:app --reload --host 0.0.0.0 --port 8000

test:
	$(BIN)/pytest

clean:
	rm -rf $(VENV)
	find . -type f -name "*.pyc" -delete
	find . -type d -name "__pycache__" -delete

docker-build:
	docker build -t clinic-agent .
