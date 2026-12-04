PY ?= python

.PHONY: all install world campaigns eval cases test pivot clean

all: install
	$(PY) cli.py all

install:
	$(PY) -m pip install -r requirements.txt

world:
	$(PY) cli.py world

campaigns:
	$(PY) cli.py campaigns

eval:
	$(PY) cli.py eval

cases:
	$(PY) cli.py case

test:
	$(PY) -m pytest -q tests

# usage: make pivot SEED=kycverify-659.example
pivot:
	$(PY) cli.py pivot $(SEED)

clean:
	rm -rf outputs
