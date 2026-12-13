# AVL and UVM in one testbench

Two worked examples of a testbench that holds both AVL components (Python, through cocotb) and UVM components (SystemVerilog), in one Verilator simulation. The support is part of AVL itself; the [guide](../../doc/source/uvm/uvm.rst) covers it in full.

| Example | Shows |
| --- | --- |
| [phases](phases) | The AVL and UVM phases moving together: every phase is checked for alignment from both sides, with UVM busy for 100ns, AVL for 250ns, and an AVL phase UVM does not have |
| [adder](adder) | A UVM sequence, sequencer and driver stimulating an adder, checked by an AVL monitor, model and scoreboard |

## Running

You need a UVM source tree as well as the AVL development install. The examples were written against Verilator 5.048 and [Accellera UVM 2020-3.1](https://github.com/accellera-official/uvm-core).

```sh
cd examples/uvm/adder
make sim UVM_HOME=/path/to/uvm-core
make clean
```

Each example takes about a minute to build, nearly all of it compiling UVM. They are left out of the `make sim` regression in [examples](..) so that the regression does not need UVM.

A run passes only if both sides are happy: the cocotb test fails if UVM reported any `UVM_ERROR` or `UVM_FATAL`.

In `sim.log` the UVM messages come after the cocotb ones, because the two write through separate output buffers. The times on the messages show the real order.

## What makes it work

Each example has a UVM half in `sv/tb.sv` and an AVL half in `cocotb/example.py`. One line in the testbench module joins them:

```systemverilog
avl_uvm avl_uvm();
```

and the file it comes from is compiled after UVM ([sim.mk](sim.mk)):

```make
VERILOG_SOURCES += $(UVM_HOME)/src/uvm_pkg.sv
VERILOG_SOURCES += $(shell avl-get-verilog)
```

Nothing else refers to the other side. The UVM test calls `run_test()` as usual, and the cocotb test creates its environment and awaits `start()` as usual. From there each phase starts and ends on both sides together.

## The examples

**phases** has no design. The UVM test and the AVL environment each log every phase and check that the other side is in the same one. UVM objects to the run phase for 100ns and AVL for 250ns. When AVL lets go, the UVM test objects for a further 20ns from `phase_ready_to_end()`, so the run phase ends at 270ns for both. AVL then runs a 50ns phase of its own that UVM does not have, and both check that the extract phase starts at 320ns. The checks read the `avl_uvm` signals, which a real testbench never needs to do.

**adder** is the shape of a real mixed testbench. The stimulus is plain UVM: a sequence of 20 random additions on a `uvm_sequencer`, and a `uvm_driver` on the adder's pins. The checking is plain AVL: a monitor on the same pins, a model, and a scoreboard. Only UVM raises objections: one for the sequence, and one more from `phase_ready_to_end()` to let the last result through, the usual UVM drain idiom. The AVL components run until both have dropped, and an AVL-only phase after RUN checks that the run phase ended at 510ns, after the drain. The AVL scoreboard then reports in the report phase, on both sides together.

[sim.mk](sim.mk) holds the build settings both examples share, including the switches Verilator needs to build UVM. With UVM in the testbench Verilator cannot make every signal visible to cocotb, so `adder` names the design in `sv/tb.vlt` for its monitor to read the pins.
