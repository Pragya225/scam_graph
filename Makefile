PY ?= python

.PHONY: all install world campaigns eval cases business business-eval
.PHONY: serve test pivot clean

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

business:
	$(PY) cli.py business $(if $(SAMPLE),--sample $(SAMPLE),"$(QUERY)") $(if $(CHOOSE),--choose $(CHOOSE),)

business-eval:
	$(PY) cli.py business-eval

serve:
	$(PY) cli.py serve

test:
	$(PY) -m pytest -q tests

# usage: make pivot SEED=kycverify-659.example
pivot:
	$(PY) cli.py pivot $(SEED)

clean:
	$(PY) -c "import shutil; shutil.rmtree('outputs', ignore_errors=True)"
