# Copyright 2024 Apheleia
#
# Description:
# Apheleia Verification Library - combined AVL / UVM testbench, phase alignment

from __future__ import annotations

from typing import Any

import cocotb
from cocotb.triggers import ValueChange

from .log import Log
from .phase import Phase
from .phase_manager import PhaseManager


class Uvm:
    """
    A testbench that holds both AVL components and SystemVerilog UVM
    components.

    The testbench instantiates the ``avl_uvm`` module (``avl_uvm.sv``, shipped
    with AVL; ``avl-get-verilog`` prints its path) at its top level, named
    ``avl_uvm``. :meth:`avl.Component.start` finds it, and from then on keeps
    the AVL phases in step with the UVM phases and fails the test if UVM
    reported an error. Nothing has to be called.
    """

    PHASES = (
        "BUILD",
        "CONNECT",
        "END_OF_ELABORATION",
        "START_OF_SIMULATION",
        "RUN",
        "EXTRACT",
        "CHECK",
        "REPORT",
        "FINAL",
    )
    """The UVM common domain, in order. A phase's position (from 1) is the
    number both sides use for it on the ``avl_uvm_if`` signals."""

    _TOP_DOWN = ("BUILD", "FINAL")
    """The phases UVM runs top-down; the rest are bottom-up."""

    _hdl: Any = None
    """Handle to the avl_uvm_if instance, or None when not aligning with UVM."""

    _done: int = 0
    """Number of the last phase AVL has agreed with UVM to end."""

    @staticmethod
    def enable(hdl: Any) -> None:
        """
        Align the AVL phases with UVM. :meth:`avl.Component.start` calls this
        itself when the testbench has an ``avl_uvm`` instance at its top level;
        call it, before the environment is started, only when the instance is
        somewhere else or has another name::

            avl.Uvm.enable(dut.u_tb.avl_uvm)

        The phases of the UVM common domain that AVL lacks (it has RUN and
        REPORT by default) are added, so that components may implement
        ``build_phase``, ``connect_phase`` and so on. Phases the testbench has
        added itself keep their place.

        :param hdl: Handle to the ``avl_uvm`` instance in the testbench.
        """
        Uvm._hdl = hdl.phases
        Uvm._done = 0

        # A missing phase goes directly before the next UVM phase AVL does have,
        # or last if there is none. Phases the testbench added itself therefore
        # keep their place: one added after RUN still follows RUN directly.
        for i, name in enumerate(Uvm.PHASES):
            if name in PhaseManager._phases:
                continue

            later = [PhaseManager._phases[n] for n in Uvm.PHASES[i + 1:] if n in PhaseManager._phases]
            if later:
                after = later[0].prev
            else:
                after = PhaseManager._first
                while after is not None and after.next is not None:
                    after = after.next
            PhaseManager.add_phase(name, after, top_down=name in Uvm._TOP_DOWN)

    @staticmethod
    def _detect_() -> None:
        """
        Look for an ``avl_uvm`` instance at the top level of the testbench,
        and :meth:`enable` the alignment if there is one.
        """
        if Uvm._hdl is not None:
            return

        try:
            hdl = cocotb.top.avl_uvm
            hdl.phases.avl_phase  # noqa: B018 - is it the AVL module?
        except AttributeError:
            return

        Uvm.enable(hdl)

    @staticmethod
    def enabled() -> bool:
        """
        :returns: True if the AVL phases are being aligned with UVM.
        :rtype: bool
        """
        return Uvm._hdl is not None

    @staticmethod
    def phase_index(name: str) -> int:
        """
        Number shared with UVM for a phase.

        :param name: Name of the phase, in any case.
        :type name: str
        :returns: 1 (build) to 9 (final), or 0 if UVM has no such common phase.
        :rtype: int
        """
        name = name.upper()
        return Uvm.PHASES.index(name) + 1 if name in Uvm.PHASES else 0

    @staticmethod
    async def _wait_until_(signal: Any, condition) -> None:
        """
        Wait until ``condition(int(signal.value))`` holds. Returns at once if
        it already does.

        :param signal: Handle to a signal of the ``avl_uvm_if`` interface.
        :param condition: Function of the signal's integer value.
        """
        while not condition(int(signal.value)):
            await ValueChange(signal)

    @staticmethod
    async def _start_phase_(phase: Phase) -> None:
        """
        Ask UVM for a phase, and wait for UVM to start it. UVM does not start
        it until its own previous phase has ended.

        :param phase: The phase AVL is about to start.
        :type phase: Phase
        """
        k = Uvm.phase_index(phase.name)
        if Uvm._hdl is None or not k:
            return

        Uvm._hdl.avl_phase.value = k
        await Uvm._wait_until_(Uvm._hdl.uvm_phase, lambda v: v >= k)

    @staticmethod
    async def _end_phase_(phase: Phase) -> None:
        """
        Wait for the end of a phase: until AVL has no objections and, for a
        phase UVM also has, until UVM has none at the same moment and has then
        ended the phase.

        :param phase: The phase AVL is running.
        :type phase: Phase
        """
        k = Uvm.phase_index(phase.name)
        if Uvm._hdl is None or not k:
            await phase.wait_for_objections()
            return

        while True:
            while phase.objections:
                phase._objection_ev.clear()
                await phase._objection_ev.wait()

            # An objection may be raised while waiting for UVM: look again
            await Uvm._wait_until_(Uvm._hdl.uvm_done, lambda v: v >= k)
            if not phase.objections:
                break

        Uvm._hdl.avl_done.value = k
        Uvm._done = k

        # UVM may not be finished after all: a component can object again when
        # asked to end the phase. Leave the phase when UVM has.
        await Uvm._wait_until_(Uvm._hdl.uvm_ended, lambda v: v >= k)

    @staticmethod
    async def _finish_() -> None:
        """
        After AVL's last phase: let UVM run to the end of its final phase, and
        fail the test if UVM reported any UVM_ERROR or UVM_FATAL.
        """
        if Uvm._hdl is None:
            return

        last = len(Uvm.PHASES)
        if Uvm._done < last:
            Uvm._hdl.avl_phase.value = last + 1
            Uvm._hdl.avl_done.value = last
        await Uvm._wait_until_(Uvm._hdl.uvm_ended, lambda v: v >= last)

        errors = int(Uvm._hdl.uvm_errors.value)
        if errors:
            Log.fatal(f"UVM reported {errors} UVM_ERROR / UVM_FATAL message(s)", "avl.uvm")


__all__ = ["Uvm"]
