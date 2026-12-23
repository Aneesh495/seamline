MAKEFLAGS += --no-print-directory
PYTHON ?= python3
CUE ?= $(CURDIR)/.build/cue

.PHONY: bootstrap test demo
bootstrap:
	./scripts/bootstrap-cue.sh

test:
	CUE="$(CUE)" $(PYTHON) -m unittest discover -s tests -v

demo:
	@CUE="$(CUE)" $(PYTHON) scripts/analyze.py
