// Copyright 2026 Apheleia
//
// Description:
// Synthetic RTL for the AVL mutation testing "signal" example.
//
// Two pairs of signals that could each be mistaken for the other: the inputs
// a and b, and the intermediates lo and hi. Every read of one of them is a
// site, and its substitute is the other of its pair. valid_in is read too, but
// nothing else here is like it that it could be swapped for, so it is not.
//
// Deliberately tiny. It exists so that one class of defect can be seen on its
// own, against a testbench small enough to read in one sitting.

module example_hdl(
    input  logic       clk,
    input  logic       rst_n,
    input  logic       valid_in,
    input  logic [7:0]  a,
    input  logic [7:0]  b,
    output logic       valid_out,
    output logic [8:0]  y
);

    logic [7:0] lo;
    logic [7:0] hi;

    // The bits a and b share, and the bits either has. Their difference is
    // the bits exactly one of them has: a ^ b.
    assign lo = a & b;
    assign hi = a | b;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            valid_out <= 1'b0;
            y         <= '0;
        end
        else begin
            valid_out <= valid_in;
            y         <= {1'b0, hi} - {1'b0, lo};
        end
    end

endmodule : example_hdl
