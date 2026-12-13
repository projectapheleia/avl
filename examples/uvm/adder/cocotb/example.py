# Copyright 2024 Apheleia
#
# Description:
# Apheleia Verification Library (AVL) / UVM integration - UVM stimulus, AVL checking
#
# An ordinary AVL monitor, model and scoreboard check an adder that is driven
# by a UVM agent (sv/tb.sv). Nothing here refers to UVM.

import copy

import avl
import cocotb
from cocotb.triggers import FallingEdge, RisingEdge
from cocotb.utils import get_sim_time


class adder_item(avl.SequenceItem):
    def __init__(self, name, parent_sequence):
        super().__init__(name, parent_sequence)

        self.a = avl.Uint8(0, fmt=str)
        self.b = avl.Uint8(0, fmt=str)
        self.c = avl.Logic(0, fmt=str, auto_random=False, width=9)


class adder_monitor(avl.Monitor):
    def __init__(self, name, parent):
        super().__init__(name, parent)
        self.hdl = avl.Factory.get_variable(f"{self.get_full_name()}.hdl", None)

    async def run_phase(self):
        while True:
            await RisingEdge(self.hdl.clk)
            if self.hdl.rst_n.value != 1 or self.hdl.valid_in.value != 1:
                continue

            item = adder_item("item", None)
            item.a.value = int(self.hdl.a.value)
            item.b.value = int(self.hdl.b.value)

            # The result is registered: it is stable by the falling edge
            # (fatal(), unlike error(), fails the test)
            await FallingEdge(self.hdl.clk)
            if self.hdl.valid_out.value != 1:
                self.fatal("valid_out not set")
            item.c.value = int(self.hdl.c.value)
            self.item_export.write(item)


class adder_model(avl.Model):
    async def run_phase(self):
        while True:
            monitor_item = await self.item_port.blocking_get()
            model_item = copy.deepcopy(monitor_item)
            model_item.c.value = monitor_item.a.value + monitor_item.b.value
            self.item_export.write(model_item)


class adder_scoreboard(avl.Scoreboard):
    # As avl.Scoreboard, but a mismatch fails the test: the stock scoreboard
    # reports one with error(), which only logs
    async def run_phase(self):
        while True:
            before = await self.before_port.blocking_pop()
            after = await self.after_port.blocking_pop()
            if not before.compare(after):
                self.fatal(f"Expected {before.c.value}, design gave {after.c.value}")
            self.compare_count += 1

    async def report_phase(self):
        self.info(f"AVL scoreboard compared {self.compare_count} items")
        if self.compare_count != 20:
            self.fatal(f"Expected 20 items, compared {self.compare_count}")


class example_env(avl.Env):
    async def build_phase(self):
        self.mon = adder_monitor("mon", self)
        self.model = adder_model("model", self)
        self.sb = adder_scoreboard("sb", self)

    async def connect_phase(self):
        self.mon.item_export.connect(self.model.item_port)
        self.mon.item_export.connect(self.sb.after_port)
        self.model.item_export.connect(self.sb.before_port)

    # No objection is raised: the run phase lasts as long as UVM's does. That
    # is the 20 items (to 490ns) and the 20ns the UVM test then drains for.
    # This phase, which only AVL has, follows RUN directly and checks it.
    async def post_run_phase(self):
        if get_sim_time("ns") != 510:
            self.fatal(f"Run phase ended at {get_sim_time('ns')}ns, expected 510ns")


@cocotb.test
async def test(dut):
    # The monitor watches the pins of the design
    avl.Factory.set_variable("env.mon.hdl", dut.dut)

    # An AVL phase with no UVM counterpart, for the check in example_env
    avl.PhaseManager.add_phase("POST_RUN", after=avl.PhaseManager.get_phase("RUN"), top_down=False)

    e = example_env("env", None)
    await e.start()
