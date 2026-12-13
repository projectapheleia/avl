// Copyright 2024 Apheleia
//
// Description:
// Apheleia Verification Library (AVL) / UVM integration
//
// For a testbench that holds both AVL components (Python, through cocotb) and
// UVM components. Instantiate this module once, named avl_uvm, in the top
// level of the testbench:
//
//     avl_uvm avl_uvm();
//
// The phases of the UVM common domain (build to final) then start and end
// together with the AVL phases of the same names, and the cocotb test ends the
// simulation, failing if UVM reported a UVM_ERROR or UVM_FATAL. Nothing else
// is needed on either side: no call, no import, and no change to any UVM or
// AVL component. AVL finds the instance by its name.
//
// Compile after uvm_pkg. The path of this file is printed by: avl-get-verilog

`ifndef AVL_UVM_SV
`define AVL_UVM_SV

// The signals AVL and UVM agree each phase change over. AVL and UVM cannot
// call each other, but both can see signals: cocotb through VPI, UVM classes
// through a virtual interface. Nothing is clocked - every handshake is level
// based, so it completes in zero simulation time.
//
// Phases are numbered in the order of the UVM common domain (1 = build ...
// 9 = final, see avl_uvm_pkg::avl_uvm_phase_index).
//
//  start : AVL writes avl_phase = k when it is ready to start phase k.
//          UVM waits for that, writes uvm_phase = k, and starts phase k.
//          AVL starts its own phase k once it sees uvm_phase = k.
//
//  end   : UVM writes uvm_done = k when it has nothing left to do in phase k
//          (at once for a function phase; when every UVM objection has been
//          dropped for a task phase) and then holds the phase open.
//          AVL writes avl_done = k when uvm_done = k and it has no objections
//          of its own. That releases UVM, which writes uvm_ended = k when the
//          phase is over; for a task phase that may be later, if a UVM
//          component objected again on being asked to end. AVL leaves its
//          phase k when it sees uvm_ended = k.
//
// (The "verilator public_flat_rw" comments make the signals visible to cocotb
// under Verilator, where a testbench with UVM in it cannot make every signal
// public. Other simulators ignore them.)
interface avl_uvm_if;
    int avl_phase  /* verilator public_flat_rw */ = 0;
    int avl_done   /* verilator public_flat_rw */ = 0;
    int uvm_phase  /* verilator public_flat_rw */ = 0;
    int uvm_done   /* verilator public_flat_rw */ = 0;
    int uvm_ended  /* verilator public_flat_rw */ = 0;

    // Number of UVM_ERROR and UVM_FATAL reports, valid once uvm_ended = 9
    int uvm_errors /* verilator public_flat_rw */ = 0;
endinterface : avl_uvm_if

package avl_uvm_pkg;

    import uvm_pkg::*;
    `include "uvm_macros.svh"

    // Number shared with AVL for each phase of the UVM common domain, 0 for any
    // other phase. Phases numbered 0 are not aligned and run freely.
    function automatic int avl_uvm_phase_index(uvm_phase phase);
        if (phase.get_phase_type() != UVM_PHASE_NODE) return 0;
        if (phase.get_domain_name() != "common")      return 0;
        case (phase.get_name())
            "build"               : return 1;
            "connect"             : return 2;
            "end_of_elaboration"  : return 3;
            "start_of_simulation" : return 4;
            "run"                 : return 5;
            "extract"             : return 6;
            "check"               : return 7;
            "report"              : return 8;
            "final"               : return 9;
            default               : return 0;
        endcase
    endfunction : avl_uvm_phase_index

    // The phase hopper is the object that walks the phase graph in the
    // Accellera UVM library (2020 onwards; it is not part of IEEE 1800.2-2020).
    // It is created through the factory, so overriding it adds a blocking step
    // between phases - which a component cannot do, as build_phase() and the
    // other function phases cannot wait.
    class avl_uvm_phase_hopper extends uvm_phase_hopper;
        `uvm_object_utils(avl_uvm_phase_hopper)

        // Set by the avl_uvm module. Without one the hopper behaves as the
        // default, apart from a zero-delay step at the start of each phase.
        // (A flag, as Verilator cannot compare a virtual interface with null.)
        static virtual avl_uvm_if vif;
        static bit                enabled = 0;

        // Replaces the default hopper before any initial block runs, so before
        // run_test() can create it - the testbench has nothing to call.
        static bit installed = install();

        static function bit install();
            uvm_phase_hopper::type_id::set_type_override(avl_uvm_phase_hopper::get_type());
            return 1;
        endfunction : install

        // Nesting of traverse_on()
        local int depth = 0;

        function new(string name = "avl_uvm_phase_hopper");
            super.new(name);
        endfunction : new

        virtual task process_phase(uvm_phase phase);
            int k;

            sync_phase(phase);

            // The avl_uvm module registers itself in an initial block, as
            // run_test() is called from one. Let every initial block start
            // before looking for it.
            #0;
            k = enabled ? avl_uvm_phase_index(phase) : 0;

            // Start: wait for AVL to finish the previous phase and ask for this one
            if (k != 0) begin
                wait (vif.avl_phase >= k);
                vif.uvm_phase = k;
            end

            start_phase(phase);
            execute_phase(phase);

            // End: UVM has nothing left to do in the phase. Wait for AVL to end
            // it too, so that phase_ended() is not called while AVL is still in
            // the phase. (A task phase has already done both in traverse_on(),
            // below. AVL being past the phase covers an AVL without it.)
            if (k != 0) begin
                if (vif.uvm_done < k) vif.uvm_done = k;
                wait (vif.avl_done >= k || vif.avl_phase > k);

                // The phase is over on both sides. After final, the verdict
                // goes first, so that it is there when AVL sees the end.
                if (k == 9) begin
                    uvm_report_server server;
                    server = uvm_report_server::get_server();
                    vif.uvm_errors = server.get_severity_count(UVM_ERROR) +
                                     server.get_severity_count(UVM_FATAL);
                end
                vif.uvm_ended = k;
            end

            end_phase(phase);
            cleanup_phase(phase);
            finish_phase(phase);
        endtask : process_phase

        // End of a task phase. The hopper calls this with READY_TO_END each time
        // every objection has been dropped, and super.traverse_on() then calls
        // phase_ready_to_end() on every component. One of those may object
        // again, to drain a scoreboard say; UVM is then not ready, and the
        // hopper comes back here when that objection drops. Otherwise, if AVL
        // has not yet agreed to end the phase, object on its behalf: the phase
        // goes back to executing, so run phase threads (drivers, monitors,
        // sequences) stay alive, and it is offered for ending again when AVL
        // lets go.
        virtual function void traverse_on(uvm_phase imp,
                                          uvm_component comp,
                                          uvm_phase node,
                                          uvm_phase_state state);
            // UVM calls this once for the phase and again, from inside that
            // call, for each component as it descends. Act when the outermost
            // call is complete, so after every component's
            // phase_ready_to_end(). (Counted, as Verilator does not reliably
            // compare comp with null.)
            depth++;
            super.traverse_on(imp, comp, node, state);
            depth--;

            if (enabled && depth == 0 && state == UVM_PHASE_READY_TO_END) begin
                int k;
                uvm_objection objection;
                k         = avl_uvm_phase_index(node);
                objection = node.get_objection();
                if (k != 0 && objection.get_objection_total(uvm_root::get()) == 0) begin
                    vif.uvm_done = k;
                    // (AVL being past the phase covers an AVL without it)
                    if (vif.avl_done < k && vif.avl_phase <= k) begin
                        node.raise_objection(this, "Waiting for AVL to end the phase");
                        fork
                            begin
                                wait (vif.avl_done >= k || vif.avl_phase > k);
                                node.drop_objection(this, "AVL has ended the phase");
                            end
                        join_none
                    end
                end
            end
        endfunction : traverse_on

    endclass : avl_uvm_phase_hopper

    // Called by the avl_uvm module
    function automatic void avl_uvm_enable(virtual avl_uvm_if vif);
        uvm_root root;

        avl_uvm_phase_hopper::vif     = vif;
        avl_uvm_phase_hopper::enabled = 1;

        // The cocotb test ends the simulation, after AVL's last phase
        root = uvm_root::get();
        root.set_finish_on_completion(0);
    endfunction : avl_uvm_enable

endpackage : avl_uvm_pkg

// Instantiate once, named avl_uvm, in the top level of the testbench
module avl_uvm;

    avl_uvm_if phases();

    initial avl_uvm_pkg::avl_uvm_enable(phases);

endmodule : avl_uvm

`endif // AVL_UVM_SV
