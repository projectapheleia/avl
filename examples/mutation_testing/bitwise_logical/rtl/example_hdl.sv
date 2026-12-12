// Copyright 2026 Apheleia
//
// Description:
// Synthetic RTL for the AVL mutation testing "bitwise_logical" example.
//
// Four bitwise operators that their logical twins cannot stand in for. Three
// work on vectors, where &&, || and ! collapse eight bits of result to one.
// The fourth is on single bits, where the pair agree - but it is written
// without parentheses, and && binds looser than | where & binds tighter.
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

    logic hit;

    // a[7] and b[7] together, or a[0]. Written with && this is a[7] && (b[7]
    // | a[0]), which a[0] alone no longer satisfies. The | is not a site:
    // a[7] & b[7] || a[0] groups the same way and means the same thing.
    assign hit = a[7] & b[7] | a[0];

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            valid_out <= 1'b0;
            y         <= '0;
        end
        else begin
            valid_out <= valid_in;
            y         <= {hit, (a & b) | ~a};
        end
    end

endmodule : example_hdl
