# Copyright 2026 Apheleia
#
# Description:
# Apheleia machine learning floating point constraints example


import avl
import cocotb
from z3 import And


class example_env(avl.Env):
    def __init__(self, name, parent):
        super().__init__(name, parent)

        # The narrow formats are solved in a wider native Z3 float, limited to
        # the format's own values, so a solution is always one the format holds.
        self.bf16 = avl.BFloat16(0.0)
        self.fp8 = avl.Fp8E4M3FN(0.0)
        self.fp8_lo = avl.Fp8E4M3FN(0.0)
        self.fp6 = avl.Fp6E3M2FN(0.0)
        self.fp4 = avl.Fp4E2M1FN(0.0)
        self.scale = avl.Fp8E8M0FNU(1.0)

        self.bf16.add_constraint("c_0", lambda x: And(x > 1e30, x < 1e31))
        self.fp8.add_constraint("c_1", lambda x: And(x >= -1.0, x <= 300.0))
        self.fp6.add_constraint("c_2", lambda x: And(x > 0.0, x < 0.25))   # subnormals only
        self.fp4.add_constraint("c_3", lambda x: x < 0.0)
        self.scale.add_constraint("c_4", lambda x: And(x >= 2.0 ** -10, x <= 2.0 ** 10))

        # A constraint between two variables
        self.add_constraint("c_5", lambda lo, hi: lo < hi, self.fp8_lo, self.fp8)

        # Constants and arithmetic mean in a constraint what they mean in Python
        # on these variables: a constant is rounded to the format first, and
        # arithmetic is done in float32 and rounded to the format, as ml_dtypes
        # does it. FP4 holds no 2.5, which rounds to 2, so x is 2 and x + 1.0 is 3.
        self.fp4_eq = avl.Fp4E2M1FN(0.0)
        self.fp4_eq.add_constraint("c_6", lambda x: And(x == 2.5, x + 1.0 == 3.0))

        # Arithmetic between two variables
        self.fp8_a = avl.Fp8E4M3FN(0.0)
        self.fp8_b = avl.Fp8E4M3FN(0.0)
        self.fp8_a.add_constraint("c_7", lambda x: And(x > 1.0, x < 8.0))
        self.add_constraint("c_8", lambda a, b: a + b == 10.0, self.fp8_a, self.fp8_b)

    def check(self):
        assert self.bf16.value > 1e30 and self.bf16.value < 1e31
        assert self.fp8.value >= -1.0 and self.fp8.value <= 300.0
        assert self.fp8_lo.value < self.fp8.value
        assert self.fp6.value > 0.0 and self.fp6.value < 0.25
        assert self.fp4.value < 0.0
        assert self.scale.value >= 2.0 ** -10 and self.scale.value <= 2.0 ** 10
        assert self.fp4_eq == 2.5 and self.fp4_eq + 1.0 == 3.0
        assert self.fp4_eq.value == 2.0
        assert self.fp8_a.value > 1.0 and self.fp8_a.value < 8.0
        assert self.fp8_a + self.fp8_b == 10.0

@cocotb.test
async def test(dut):
    e = example_env("env", None)
    for _ in range(50):
        e.randomize()
        e.check()

    for _ in range(100):
        e.bf16.randomize()
        e.fp8.randomize()
        e.fp6.randomize()
        e.fp4.randomize()
        e.scale.randomize()
        assert e.bf16.value > 1e30 and e.bf16.value < 1e31
        assert e.fp8.value >= -1.0 and e.fp8.value <= 300.0
        assert e.fp6.value > 0.0 and e.fp6.value < 0.25
        assert e.fp4.value < 0.0
        assert e.scale.value >= 2.0 ** -10 and e.scale.value <= 2.0 ** 10
