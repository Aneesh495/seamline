MAKEFLAGS += --no-print-directory
PYTHON ?= python3
CUE ?= $(CURDIR)/.build/cue

VERSION := $(shell cat VERSION)

.PHONY: bootstrap test demo package
bootstrap:
	./scripts/bootstrap-cue.sh

test:
	CUE="$(CUE)" $(PYTHON) -m unittest discover -s tests -v

demo:
	@CUE="$(CUE)" $(PYTHON) scripts/analyze.py
package:
	@mkdir -p dist
	$(PYTHON) scripts/package.py dist/seamline-$(VERSION).tar.gz
