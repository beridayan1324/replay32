# replaybench: build the example replays and run the tests.
#
#   make            build the clap_switch replay and device simulator
#   make test       round-trip and fidelity self-test (tests/selftest.py)
#   make tapes      regenerate the clap_switch demo tapes
#   make clean
#
# Needs a C++17 compiler (g++ or clang++) and Python 3.

CXX      ?= g++
CXXFLAGS ?= -std=gnu++17 -O2 -ffp-contract=off -Wall -Wextra -Wno-unused-parameter
PYTHON   ?= python3
BUILD    := build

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
	$(PYTHON) $(EXAMPLE)/demo/make_tapes.py

test: all
	$(PYTHON) tests/selftest.py

clean:
	rm -rf $(BUILD) $(EXAMPLE)/.rbtune

.PHONY: all tapes test clean
