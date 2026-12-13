// Copyright 2024 Apheleia
//
// Description:
// Apheleia Verification Library (AVL) / UVM integration - aligned phases
//
// A UVM test and an AVL environment (cocotb/example.py) share one simulation
// and step through the UVM common phases together. No design is involved.

`timescale 1ns/1ps

package example_pkg;

    import uvm_pkg::*;
    import avl_uvm_pkg::*;
    `include "uvm_macros.svh"

    class example_test extends uvm_test;
        `uvm_component_utils(example_test)

        function new(string name, uvm_component parent);
            super.new(name, parent);
        endfunction : new

        // Called at the start of every phase: AVL must have asked for exactly
        // this phase, having finished the one before it. A testbench never
        // needs to look at these signals; only this check does.
        function void check_aligned(uvm_phase phase);
            virtual avl_uvm_if avl_uvm;
            int                k;
            avl_uvm = avl_uvm_phase_hopper::vif;
            k       = avl_uvm_phase_index(phase);
            `uvm_info("PHASE", $sformatf("UVM %s", phase.get_name()), UVM_NONE)
            if (avl_uvm.avl_phase != k)
                `uvm_error("PHASE", $sformatf("UVM is in phase %0d, AVL in phase %0d",
                                              k, avl_uvm.avl_phase))
            if (k > 1 && avl_uvm.avl_done != k - 1)
                `uvm_error("PHASE", $sformatf("UVM started phase %0d before AVL ended phase %0d",
                                              k, k - 1))
        endfunction : check_aligned

        function void build_phase(uvm_phase phase);
            check_aligned(phase);
        endfunction : build_phase

        function void connect_phase(uvm_phase phase);
            check_aligned(phase);
        endfunction : connect_phase

        function void end_of_elaboration_phase(uvm_phase phase);
            check_aligned(phase);
        endfunction : end_of_elaboration_phase

        function void start_of_simulation_phase(uvm_phase phase);
            check_aligned(phase);
        endfunction : start_of_simulation_phase

        // UVM is busy for 100ns. AVL is busy for 250ns, and the run phase does
        // not end for either until then (and see phase_ready_to_end, below).
        task run_phase(uvm_phase phase);
            check_aligned(phase);
            phase.raise_objection(this);
            #100ns;
            `uvm_info("PHASE", "UVM run: dropping objection", UVM_NONE)
            phase.drop_objection(this);
        endtask : run_phase

        // UVM is asked whether the run phase may end twice: at 100ns, when its
        // own objection drops, and at 250ns, when AVL's does. The second time
        // it objects for a further 20ns. AVL has already let go, but does not
        // leave its run phase until UVM has.
        int unsigned asked = 0;

        function void phase_ready_to_end(uvm_phase phase);
            if (phase.get_name() != "run") return;
            asked++;
            if (asked == 2) begin
                phase.raise_objection(this, "drain");
                fork
                    begin
                        #20ns;
                        `uvm_info("PHASE", "UVM run: drained", UVM_NONE)
                        phase.drop_objection(this, "drain");
                    end
                join_none
            end
        endfunction : phase_ready_to_end

        function void extract_phase(uvm_phase phase);
            check_aligned(phase);
            // 270ns for the run phase, then 50ns for an AVL phase UVM does not have
            if ($realtime != 320.0)
                `uvm_error("PHASE", $sformatf("UVM extract phase started at %0.0fns, expected 320ns", $realtime))
        endfunction : extract_phase

        function void check_phase(uvm_phase phase);
            check_aligned(phase);
        endfunction : check_phase

        function void report_phase(uvm_phase phase);
            check_aligned(phase);
        endfunction : report_phase

        function void final_phase(uvm_phase phase);
            check_aligned(phase);
        endfunction : final_phase

    endclass : example_test

endpackage : example_pkg

module tb;

    import uvm_pkg::*;
    import example_pkg::*;

    // The one line that lets AVL components share this testbench
    avl_uvm avl_uvm();

    initial run_test("example_test");

endmodule : tb
