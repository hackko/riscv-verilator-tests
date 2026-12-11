# riscv-verilator-tests
#
#   make test                       run the whole suite (PicoRV32 + Spike + trace compare)
#   make test ARGS="--only add sub" run some tests
#   make experiments                run every experiment in docs/EXPERIMENTOS.md
#   make sim BARREL=0 FASTMUL=1     build a simulator with other core options
#   make clean
#
# Each core configuration gets its own simulator binary in build/sim_<config>/.

BARREL  ?= 1
FASTMUL ?= 0
BUG     ?= 0
TRACE   ?= 0
CONFIG  := b$(BARREL)_m$(FASTMUL)_bug$(BUG)$(if $(filter 1,$(TRACE)),_vcd,)
SIMDIR  := build/sim_$(CONFIG)

RTL     := third_party/picorv32/picorv32.v rtl/test_soc.sv
VFLAGS  := --cc --exe --build -j 0 --top-module test_soc -Wno-fatal -Wno-lint -Wno-style \
           +define+RISCV_FORMAL \
           -GBARREL_SHIFTER=$(BARREL) -GENABLE_FAST_MUL=$(FASTMUL) -GINJECT_BUG=$(BUG) \
           --Mdir $(SIMDIR)
ifeq ($(TRACE),1)
VFLAGS  += --trace -CFLAGS -DVM_TRACE=1
endif

.PHONY: sim test experiments clean
sim: $(SIMDIR)/Vtest_soc
$(SIMDIR)/Vtest_soc: $(RTL) sim/tb.cpp
	@mkdir -p $(SIMDIR)
	verilator $(VFLAGS) $(abspath $(RTL)) $(abspath sim/tb.cpp)

test:
	python3 scripts/run_suite.py $(ARGS)

experiments:
	python3 scripts/experiments.py

clean:
	rm -rf build
