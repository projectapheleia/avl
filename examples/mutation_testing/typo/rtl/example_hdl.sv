// Copyright 2026 Apheleia
//
// Description:
// Synthetic RTL for the AVL mutation testing "typo" example.
//
// One of each operator the typo class knows: an arithmetic right shift and a
// logical one, both of a signed value, an xor and an xnor. Each is a single
// character from its neighbour.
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

    logic signed [7:0] level;
    logic signed [7:0] trend;
    logic signed [7:0] drop;
    logic signed [7:0] fold;

    assign level = a;
    assign trend = b;

    // Arithmetic: the sign of level is shifted in at the top. >> shifts in
    // zeros, so the two part company whenever level is negative.
    assign drop = level >>> 2;

    // Logical, on purpose: the sign of trend is shifted out of the way.
    assign fold = trend >> 1;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            valid_out <= 1'b0;
            y         <= '0;
        end
        else begin
            valid_out <= valid_in;
            y         <= {a[0] ~^ b[0], drop ^ fold};
        end
    end

endmodule : example_hdl
