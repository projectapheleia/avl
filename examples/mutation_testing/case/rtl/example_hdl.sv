// Copyright 2026 Apheleia
//
// Description:
// Synthetic RTL for the AVL mutation testing "case" example.
//
// A four way decode on the low two bits of a, with the fourth way left to the
// default. Each pair of neighbouring items can have its bodies exchanged, and
// each item can go missing so that its label takes the default instead.
//
// A second decode, on the high four bits of a, has a wildcard label. Each of
// its two wildcard digits can be pinned, so that the item matches half of the
// encodings it should.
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

    logic [7:0] picked;
    logic       marked;

    always_comb begin
        unique case (a[1:0])
            2'd0:    picked = b;
            2'd1:    picked = ~b;
            2'd2:    picked = {b[3:0], b[7:4]};
            default: picked = 8'd0;
        endcase
    end

    always_comb begin
        unique casez (a[7:4])
            4'b1?0?: marked = 1'b1;
            default: marked = 1'b0;
        endcase
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            valid_out <= 1'b0;
            y         <= '0;
        end
        else begin
            valid_out <= valid_in;
            y         <= {marked, picked};
        end
    end

endmodule : example_hdl
