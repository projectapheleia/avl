# Copyright 2024 Apheleia
#
# Description:
# Apheleia Verification Library (AVL) / UVM integration - aligned phases
#
# An AVL environment and a UVM test (sv/tb.sv) share one simulation and step
# through the UVM common phases together.

import avl
import cocotb
from cocotb.triggers import Timer
from cocotb.utils import get_sim_time


class example_env(avl.Env):
    def __init__(self, name, parent):
        super().__init__(name, parent)
        # A testbench never needs to look at these signals; only the checks in
        # this example do
        self.hdl = cocotb.top.avl_uvm.phases
        self.seen = []

    def check_aligned(self, name):
        """
        Called in every phase: UVM must have started exactly this phase.
        (fatal() is used for the checks as, unlike error(), it fails the test.)
        """
        k = avl.Uvm.phase_index(name)
        self.info(f"AVL {name.lower()}")
        self.seen.append(name)

        if int(self.hdl.uvm_phase.value) != k:
            self.fatal(f"AVL is in phase {k}, UVM in phase {int(self.hdl.uvm_phase.value)}")
        if k > 1 and int(self.hdl.uvm_ended.value) < k - 1:
            self.fatal(f"AVL started phase {k} before UVM ended phase {k - 1}")

    async def build_phase(self):
        self.check_aligned("BUILD")

    async def connect_phase(self):
        self.check_aligned("CONNECT")

    async def end_of_elaboration_phase(self):
        self.check_aligned("END_OF_ELABORATION")

    async def start_of_simulation_phase(self):
        self.check_aligned("START_OF_SIMULATION")

    # AVL is busy for 250ns. UVM is busy for only 100ns, but its run phase does
    # not end until this objection is dropped.
    async def run_phase(self):
        self.check_aligned("RUN")
        self.raise_objection()
        await Timer(250, "ns")
        self.info("AVL run: dropping objection")
        self.drop_objection()

    # A phase UVM does not have (added in the test, below). It is not aligned:
    # UVM, which has also left its run phase, waits before extract until this
    # has finished. After RUN such a phase may consume time.
    async def settle_phase(self):
        self.info("AVL settle (UVM has no such phase)")
        # 250ns of AVL objection, then 20ns for which UVM drained (sv/tb.sv)
        if get_sim_time("ns") != 270:
            self.fatal(f"AVL run phase ended at {get_sim_time('ns')}ns, expected 270ns")
        if int(self.hdl.uvm_phase.value) != avl.Uvm.phase_index("RUN"):
            self.fatal("UVM did not wait for the AVL settle phase")
        self.raise_objection()
        await Timer(50, "ns")
        self.drop_objection()

    async def extract_phase(self):
        self.check_aligned("EXTRACT")
        if get_sim_time("ns") != 320:
            self.fatal(f"AVL extract phase started at {get_sim_time('ns')}ns, expected 320ns")

    async def check_phase(self):
        self.check_aligned("CHECK")

    async def report_phase(self):
        self.check_aligned("REPORT")

    async def final_phase(self):
        self.check_aligned("FINAL")
        if tuple(self.seen) != avl.Uvm.PHASES:
            self.fatal(f"Phases run out of order: {self.seen}")


@cocotb.test
async def test(dut):
    # An AVL phase with no UVM counterpart, between RUN and EXTRACT
    avl.PhaseManager.add_phase("SETTLE", after=avl.PhaseManager.get_phase("RUN"), top_down=False)

    # Nothing else here is specific to UVM: AVL finds the avl_uvm instance in sv/tb.sv
    e = example_env("env", None)
    await e.start()
