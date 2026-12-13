#Copyright 2024 Apheleia
#
#Description:
# Apheleia Verification Library (AVL) / UVM integration examples
#
# Shared by the examples in this directory, each of which includes it from a
# Makefile of its own. (The other AVL examples link their Makefile to
# ../sim.mk; these do not, so that the top-level "make sim" regression, which
# runs every linked Makefile, does not need a UVM installation.)
#
#     make sim UVM_HOME=/path/to/uvm-core
#
# Tested with Verilator 5.048 and Accellera UVM 2020-3.1
# (https://github.com/accellera-official/uvm-core).

SIM                  ?= verilator
TOPLEVEL_LANG        ?= verilog

ifndef UVM_HOME
$(error Set UVM_HOME to a UVM source tree (the directory holding src/uvm_pkg.sv))
endif

# UVM first, then AVL's avl_uvm module, then the testbench. (An example with
# a design adds it to VERILOG_SOURCES before including this file.)
VERILOG_SOURCES      := $(UVM_HOME)/src/uvm_pkg.sv $(shell avl-get-verilog) $(VERILOG_SOURCES)
VERILOG_SOURCES      += $(sort $(wildcard $(CURDIR)/sv/*.sv))
VERILOG_INCLUDE_DIRS += $(UVM_HOME)/src

TOPLEVEL             := tb
MODULE               ?= example
PYTHONPATH           := $(CURDIR)/cocotb$(if $(PYTHONPATH),:$(PYTHONPATH))
export PYTHONPATH

COCOTB_RANDOM_SEED   ?= 1
export COCOTB_RANDOM_SEED

ifeq ($(SIM), verilator)
# UVM needs --timing. Its DPI code is not built: UVM_NO_DPI selects the
# SystemVerilog fallbacks. The warnings turned off are all raised by UVM itself.
EXTRA_ARGS           += --timing +define+UVM_NO_DPI
EXTRA_ARGS           += -Wno-fatal -Wno-lint -Wno-style -Wno-SYMRSVDWORD -Wno-IGNOREDRETURN -Wno-ZERODLY
# The generated C++ is large; optimising it takes far longer than it saves here
EXTRA_ARGS           += -j 0 -CFLAGS -O0
VERILOG_SOURCES      += $(sort $(wildcard $(CURDIR)/sv/*.vlt))
endif

include $(shell cocotb-config --makefiles)/Makefile.sim

ifeq ($(SIM), verilator)
# cocotb adds --public-flat-rw, which makes every signal - including those in
# uvm_pkg - public, and the UVM library does not compile that way. Mark the
# signals Python uses, or list their modules in a .vlt file (see adder/sv).
COMPILE_ARGS         := $(filter-out --public-flat-rw,$(COMPILE_ARGS))
endif

clean::
	rm -rf cocotb/__pycache__/
	rm -rf *.txt *.xml *.json *.csv *.yaml *.vcd *.png sim.log html transcript modelsim.ini ucli.key
