// Copyright 2026 Apheleia
//
// Description:
// Synthetic RTL for the AVL mutation testing "logical_bitwise" example.
//
// Three logical operators that their bitwise twins cannot stand in for. Two
// test a vector for being non-zero, where && and ! ask a different question
// from & and ~. The third is on single bits, where the pair agree - but it is
// written without parentheses, and | binds tighter than && where || does not.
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

    logic pair;
    logic idle;
    logic grant;

    always_comb begin
        // Both operands are non-zero. a & b asks instead whether they have a
        // bit in common, which 8'h0F and 8'hF0 do not.
        pair = 1'b0;
        if (a && b) begin
            pair = 1'b1;
        end

        // b is zero. ~b is non-zero for every b but 8'hFF.
        idle = 1'b0;
        if (!b) begin
            idle = 1'b1;
        end
    end

    // a[7], or b[7] and a[0] together. Written with | this is (a[7] | b[7])
    // && a[0], which a[7] alone no longer satisfies. The && is not a site:
    // a[7] || b[7] & a[0] groups the same way and means the same thing.
    assign grant = a[7] || b[7] && a[0];

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            valid_out <= 1'b0;
            y         <= '0;
        end
        else begin
            valid_out <= valid_in;
            y         <= {6'd0, grant, pair, idle};
        end
    end

endmodule : example_hdl
