// Copyright 2024 Apheleia
//
// Description:
// Apheleia Verification Library (AVL) / UVM integration - UVM stimulus, AVL checking
//
// An ordinary UVM agent (sequence, sequencer and driver, below) drives an
// adder. An ordinary AVL monitor, model and scoreboard (cocotb/example.py)
// check it. The two halves know nothing of each other.

`timescale 1ns/1ps

interface adder_if(input logic clk, input logic rst_n);
    logic       valid_in = 0;
    logic [7:0] a        = 0;
    logic [7:0] b        = 0;
    logic       valid_out;
    logic [8:0] c;
endinterface : adder_if

package example_pkg;

    import uvm_pkg::*;
    `include "uvm_macros.svh"

    class adder_item extends uvm_sequence_item;
        `uvm_object_utils(adder_item)

        rand bit [7:0] a;
        rand bit [7:0] b;

        function new(string name = "adder_item");
            super.new(name);
        endfunction : new

    endclass : adder_item

    class adder_sequence extends uvm_sequence #(adder_item);
        `uvm_object_utils(adder_sequence)

        int unsigned n_items = 20;

        function new(string name = "adder_sequence");
            super.new(name);
        endfunction : new

        task body();
            repeat (n_items) begin
                req = adder_item::type_id::create("req");
                start_item(req);
                if (!req.randomize())
                    `uvm_error("SEQ", "randomize failed")
                finish_item(req);
            end
        endtask : body

    endclass : adder_sequence

    class adder_driver extends uvm_driver #(adder_item);
        `uvm_component_utils(adder_driver)

        virtual adder_if vif;

        function new(string name, uvm_component parent);
            super.new(name, parent);
        endfunction : new

        function void build_phase(uvm_phase phase);
            if (!uvm_config_db #(virtual adder_if)::get(this, "", "vif", vif))
                `uvm_fatal("CFG", "vif not set")
        endfunction : build_phase

        task run_phase(uvm_phase phase);
            forever begin
                seq_item_port.get_next_item(req);

                // Drive the operands for one cycle
                do @(negedge vif.clk); while (!vif.rst_n);
                vif.valid_in = 1;
                vif.a        = req.a;
                vif.b        = req.b;
                @(negedge vif.clk);
                vif.valid_in = 0;

                seq_item_port.item_done();
            end
        endtask : run_phase

    endclass : adder_driver

    class example_test extends uvm_test;
        `uvm_component_utils(example_test)

        uvm_sequencer #(adder_item) sqr;
        adder_driver                drv;

        function new(string name, uvm_component parent);
            super.new(name, parent);
        endfunction : new

        function void build_phase(uvm_phase phase);
            sqr = uvm_sequencer #(adder_item)::type_id::create("sqr", this);
            drv = adder_driver::type_id::create("drv", this);
        endfunction : build_phase

        function void connect_phase(uvm_phase phase);
            drv.seq_item_port.connect(sqr.seq_item_export);
        endfunction : connect_phase

        // The UVM objections are the only ones in the testbench. When they
        // have dropped the run phase ends for the AVL components too, and both
        // sides report.
        task run_phase(uvm_phase phase);
            adder_sequence seq;
            phase.raise_objection(this);
            seq = adder_sequence::type_id::create("seq");
            seq.start(sqr);
            phase.drop_objection(this);
        endtask : run_phase

        // The usual UVM idiom for letting the last item through the design:
        // object again when the phase is first ready to end. AVL waits for
        // this too, so its monitor sees the last result.
        bit drained = 0;

        function void phase_ready_to_end(uvm_phase phase);
            if (phase.get_name() == "run" && !drained) begin
                drained = 1;
                phase.raise_objection(this, "drain");
                fork
                    begin
                        #20ns;
                        phase.drop_objection(this, "drain");
                    end
                join_none
            end
        endfunction : phase_ready_to_end

    endclass : example_test

endpackage : example_pkg

module tb;

    import uvm_pkg::*;
    import example_pkg::*;

    logic clk   = 0;
    logic rst_n = 0;

    always #5ns clk = ~clk;
    initial #100ns rst_n = 1;

    adder_if dut_if(clk, rst_n);

    example_hdl dut (
        .clk       (clk),
        .rst_n     (rst_n),
        .valid_in  (dut_if.valid_in),
        .a         (dut_if.a),
        .b         (dut_if.b),
        .valid_out (dut_if.valid_out),
        .c         (dut_if.c)
    );

    // The one line that lets AVL components share this testbench
    avl_uvm avl_uvm();

    initial begin
        uvm_config_db #(virtual adder_if)::set(null, "*", "vif", dut_if);
        run_test("example_test");
    end

endmodule : tb
