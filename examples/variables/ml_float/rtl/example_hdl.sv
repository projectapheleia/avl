typedef struct packed {
  logic        sign;
  logic [7:0]  exponent;
  logic [6:0]  mantissa;
} bf16_t;

typedef struct packed {
  logic        sign;
  logic [3:0]  exponent;
  logic [2:0]  mantissa;
} fp8_e4m3_t;

typedef struct packed {
  logic        sign;
  logic [4:0]  exponent;
  logic [1:0]  mantissa;
} fp8_e5m2_t;

typedef struct packed {
  logic        sign;
  logic [1:0]  exponent;
  logic [2:0]  mantissa;
} fp6_e2m3_t;

typedef struct packed {
  logic        sign;
  logic [1:0]  exponent;
  logic [0:0]  mantissa;
} fp4_e2m1_t;

module example_hdl();

    logic        clk;
    logic        rst_n;

    bf16_t       bf16;
    fp8_e4m3_t   fp8_e4m3;
    fp8_e5m2_t   fp8_e5m2;
    fp6_e2m3_t   fp6_e2m3;
    fp4_e2m1_t   fp4_e2m1;
    logic [7:0]  scale;

endmodule : example_hdl
