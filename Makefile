# replay32: build the example replays and run the tests.
#
#   make            build the clap_switch replay and device simulator
#   make test       round-trip and fidelity self-test (tests/selftest.py)
#   make tapes      regenerate the clap_switch demo tapes
#   make clean
#
# Needs a C++17 compiler (g++ or clang++) and Python 3.

CXX      ?= g++
CXXFLAGS ?= -std=gnu++17 -O2 -ffp-contract=off -Wall -Wextra -Wno-unused-parameter
BUILD    := build

# The first of python3 / python that really runs and is 3.9 or newer (the
# Windows Store "python3" stub does not count).  Override with PYTHON=...
ifeq ($(origin PYTHON),undefined)
PYTHON := $(shell for p in python3 python; do $$p -c "import sys; sys.exit(sys.version_info < (3, 9))" >/dev/null 2>&1 && { echo $$p; break; }; done)
endif
NEED_PYTHON = $(if $(PYTHON),,$(error no Python 3.9+ found as python3 or python; install it or pass PYTHON=...))

HOST_SRC := host/rb_host.cpp
HEADERS  := $(wildcard src/*.h host/*.h host/soc/*.h)
EXAMPLE  := examples/clap_switch

ifeq ($(OS),Windows_NT)
EXE := .exe
endif

all: $(BUILD)/clap_switch_replay$(EXE) $(BUILD)/clap_switch_devsim$(EXE)

$(BUILD)/clap_switch_replay$(EXE): $(EXAMPLE)/replay/driver.cpp $(EXAMPLE)/clap_switch.ino $(HOST_SRC) $(HEADERS)
	@mkdir -p $(BUILD)
	$(CXX) $(CXXFLAGS) -DRB_HOST -Isrc -Ihost $< $(HOST_SRC) -o $@

$(BUILD)/clap_switch_devsim$(EXE): $(EXAMPLE)/replay/devsim.cpp $(EXAMPLE)/clap_switch.ino $(HOST_SRC) $(HEADERS)
	@mkdir -p $(BUILD)
	$(CXX) $(CXXFLAGS) -DRB_HOST -DRB_DEVICE_SIM -Isrc -Ihost $< $(HOST_SRC) -o $@

ifeq ($(OS),Windows_NT)      # let "make build/clap_switch_replay" work on Windows too
build/clap_switch_replay: $(BUILD)/clap_switch_replay$(EXE)
build/clap_switch_devsim: $(BUILD)/clap_switch_devsim$(EXE)
endif

tapes: $(BUILD)/clap_switch_devsim$(EXE)
	$(NEED_PYTHON)$(PYTHON) $(EXAMPLE)/demo/make_tapes.py

test: all
	$(NEED_PYTHON)$(PYTHON) tests/selftest.py

clean:
	rm -rf $(BUILD) $(EXAMPLE)/.rbtune

.PHONY: all tapes test clean
