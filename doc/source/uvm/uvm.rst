.. _uvm:

AVL and UVM in One Testbench
============================

AVL components and SystemVerilog UVM components can live in the same testbench, in one simulation. An existing UVM \
environment can gain an AVL monitor, model or scoreboard, or an AVL environment can sit beside a UVM agent, without \
rewriting either.

The two sides stay independent. What AVL takes care of is keeping them in step:

- **Phases.** Each AVL phase starts and ends together with the UVM phase of the same name.
- **End of simulation.** The run phase lasts until neither side has an objection, both sides then report, and the \
  cocotb test fails if UVM reported a ``UVM_ERROR`` or ``UVM_FATAL``.

Setting it up
-------------

There is one line to add to the testbench, and one file to add to the build.

**1. Instantiate** ``avl_uvm`` **in the top level of the testbench**, with that instance name:

.. code-block:: systemverilog

    module tb;
        import uvm_pkg::*;

        avl_uvm avl_uvm();

        initial run_test("my_test");
    endmodule

**2. Compile** ``avl_uvm.sv`` **after UVM.** It is installed with AVL, and ``avl-get-verilog`` prints its path:

.. code-block:: make

    VERILOG_SOURCES += $(UVM_HOME)/src/uvm_pkg.sv
    VERILOG_SOURCES += $(shell avl-get-verilog)
    VERILOG_SOURCES += rtl/dut.sv tb/tb.sv

That is all. There is nothing to call, import or configure on either side, and no UVM or AVL component changes. \
The cocotb test is an ordinary AVL test:

.. code-block:: python

    @cocotb.test
    async def test(dut):
        e = my_env("env", None)
        await e.start()

:doc:`avl.Component.start() </modules/avl._core.component>` finds the ``avl_uvm`` instance at the top level of the \
testbench and does the rest. Without one, AVL behaves exactly as before.

If the instance cannot be at the top level, or must have another name, point AVL at it before starting the environment:

.. code-block:: python

    avl.Uvm.enable(dut.u_harness.avl_uvm)

Phases
------

AVL has RUN and REPORT by default. With UVM in the testbench it is given all nine phases of the UVM common domain, \
so an AVL component may implement any of them:

.. list-table::
   :header-rows: 1

   * - UVM
     - AVL
   * - ``build_phase``
     - ``async def build_phase(self)``
   * - ``connect_phase``
     - ``async def connect_phase(self)``
   * - ``end_of_elaboration_phase``
     - ``async def end_of_elaboration_phase(self)``
   * - ``start_of_simulation_phase``
     - ``async def start_of_simulation_phase(self)``
   * - ``run_phase``
     - ``async def run_phase(self)``
   * - ``extract_phase``
     - ``async def extract_phase(self)``
   * - ``check_phase``
     - ``async def check_phase(self)``
   * - ``report_phase``
     - ``async def report_phase(self)``
   * - ``final_phase``
     - ``async def final_phase(self)``

Two rules hold for each:

- **A phase starts on both sides together.** Neither side starts a phase until the other has finished the one before.
- **A phase ends on both sides together.** The run phase lasts until neither side has an objection. Either side, \
  or both, may raise objections, and a UVM component may object again from ``phase_ready_to_end()`` as usual.

So if UVM objects to the run phase for 100ns and AVL for 250ns, ``extract_phase`` is called on both sides at 250ns. \
If only UVM raises objections, the AVL monitors and scoreboards run for as long as the UVM stimulus does, and the reverse.

Phases only AVL has
~~~~~~~~~~~~~~~~~~~

An AVL phase with no UVM counterpart, added with :doc:`avl.PhaseManager </modules/avl._core.phase_manager>`, runs on \
the AVL side only and UVM waits for it. It keeps the place it was given: a phase added after RUN runs when the run phase \
has ended on both sides, and ``extract_phase`` starts on both sides when it has finished.

.. code-block:: python

    avl.PhaseManager.add_phase("SETTLE", after=avl.PhaseManager.get_phase("RUN"), top_down=False)

Phases are matched by name, so an AVL phase is aligned only if it is called what UVM calls it.

Phases only UVM has
~~~~~~~~~~~~~~~~~~~

AVL is given every phase of the UVM common domain, so none is missing; one that no AVL component implements completes \
at once. If a phase is removed from AVL after ``avl.Uvm.enable()`` has been called, UVM runs it without waiting for AVL.

The UVM run-time phases (reset, configure, main, shutdown), which UVM runs in parallel with ``run``, are not aligned.

.. warning::

    AVL phases before RUN must not consume simulation time. Any AVL phase may normally do so, but UVM requires \
    its run phase to start at time 0.

End of simulation
-----------------

The cocotb test ends the simulation. UVM does not call ``$finish`` when its phases complete; it waits for AVL's last phase.

When UVM's final phase has ended, the test fails if UVM reported any ``UVM_ERROR`` or ``UVM_FATAL``. A ``UVM_FATAL`` \
during the run stops the simulation at once, which cocotb also reports as a failure.

AVL's own ``error()`` logs but does not fail a cocotb test, with or without UVM. Use ``fatal()`` or an exception for a \
check that must fail it.

Building with Verilator
-----------------------

Verilator needs a UVM source tree and a few switches. A complete cocotb Makefile is:

.. code-block:: make

    SIM                  ?= verilator
    TOPLEVEL_LANG        ?= verilog
    UVM_HOME             ?= /path/to/uvm-core

    VERILOG_SOURCES      += $(UVM_HOME)/src/uvm_pkg.sv
    VERILOG_SOURCES      += $(shell avl-get-verilog)
    VERILOG_SOURCES      += rtl/dut.sv tb/tb.sv
    VERILOG_INCLUDE_DIRS += $(UVM_HOME)/src

    TOPLEVEL             := tb
    MODULE               := test

    # What Verilator needs to build UVM
    EXTRA_ARGS           += --timing +define+UVM_NO_DPI
    EXTRA_ARGS           += -Wno-fatal -Wno-lint -Wno-style -Wno-SYMRSVDWORD -Wno-IGNOREDRETURN -Wno-ZERODLY
    EXTRA_ARGS           += -j 0 -CFLAGS -O0

    include $(shell cocotb-config --makefiles)/Makefile.sim

    # UVM does not compile with every signal public, which cocotb asks for
    COMPILE_ARGS         := $(filter-out --public-flat-rw,$(COMPILE_ARGS))

The last line must come after the ``include``. ``examples/uvm/sim.mk`` uses these settings for the examples.

Because of that last line, cocotb sees only the signals that are marked public. ``avl_uvm`` marks its own. \
Mark the signals Python reads or drives, either where they are declared:

.. code-block:: systemverilog

    logic clk /* verilator public_flat_rw */;

or, for a module that should not be edited, in a Verilator configuration file added to ``VERILOG_SOURCES``:

.. code-block:: none

    `verilator_config
    public_flat_rw -module "dut" -var "*"

This was written against Verilator 5.048 and `Accellera UVM 2020-3.1 <https://github.com/accellera-official/uvm-core>`_. \
With a simulator that has UVM built in, enable UVM with that simulator's own switch in place of compiling ``uvm_pkg.sv``, \
and keep cocotb's defaults. Only Verilator has been tested.

How it works
------------

AVL and UVM cannot call each other, but both can see signals: cocotb through VPI, UVM classes through a virtual interface. \
``avl_uvm`` holds a handful of integer signals, on which the two sides agree each phase change. Every handshake is level \
based and takes no simulation time, and the signals appear in the waveform, which makes a stuck handshake easy to find.

Phases are numbered 1 (build) to 9 (final):

- AVL writes ``avl_phase = k`` when it is ready to start phase k, after every phase before it (AVL-only ones included) \
  has ended. UVM waits for that before starting phase k, and writes ``uvm_phase = k`` as it does. AVL starts its phase k \
  when it sees that.
- UVM writes ``uvm_done = k`` when it has no objections left in phase k, and holds the phase open. AVL writes \
  ``avl_done = k`` once it also has none, which releases UVM.
- UVM writes ``uvm_ended = k`` when the phase is over, and AVL leaves its phase k when it sees that. For the run phase \
  this can be later than the release: a UVM component may object again from ``phase_ready_to_end()``, to drain a \
  scoreboard say, and AVL waits for that too.

On the UVM side a component could not do this, because ``build_phase()`` and the other function phases cannot wait. \
``avl_uvm.sv`` instead replaces the phase hopper, the object that walks the phase graph in the Accellera UVM library \
and which is created through the factory. The replacement is installed when the simulation is initialised, before \
``run_test()`` is called, and, unless an ``avl_uvm`` instance exists, behaves as the default hopper apart from a \
zero-delay step at the start of each phase. On the AVL side the handshakes are made by \
:doc:`avl.Component.start() </modules/avl._core.component>`, through :doc:`avl.Uvm </modules/avl._core.uvm>`.

Limitations
-----------

- A UVM library with the factory-overridable ``uvm_phase_hopper`` is needed. Accellera UVM 2020-3.1 has been tested; \
  conformance to IEEE 1800.2-2020 alone is not enough, as the hopper is not part of that standard.
- One cocotb test per simulation, as UVM runs its phases once.
- Sequencers and drivers are not joined across the two sides. An AVL sequence feeds an AVL driver, and a UVM sequence \
  a UVM driver.
- An AVL objection raised after AVL has agreed to end a phase does not hold UVM back. Raise objections before \
  dropping the last one.

Examples
--------

Two examples are in ``examples/uvm``. Each is run with ``make sim UVM_HOME=/path/to/uvm-core``.

.. list-table::
   :header-rows: 1

   * - Example
     - Shows
   * - ``phases``
     - Every phase checked for alignment from both sides, with UVM busy for 100ns, AVL for 250ns, a 20ns UVM drain from ``phase_ready_to_end()``, and an AVL phase UVM does not have
   * - ``adder``
     - A UVM sequence, sequencer and driver stimulating an adder, checked by an AVL monitor, model and scoreboard
