# Copyright 2026 Apheleia
#
# Description:
# Apheleia machine learning floating point formats example


import avl
import cocotb
import numpy as np
from cocotb.triggers import Timer

NARROW = [avl.Fp8E4M3FN, avl.Fp8E5M2, avl.Fp8E4M3, avl.Fp8E3M4,
          avl.Fp8E4M3FNUZ, avl.Fp8E5M2FNUZ, avl.Fp8E4M3B11FNUZ,
          avl.Fp8E5M3FNU, avl.Fp8E8M0FNU,
          avl.Fp6E2M3FN, avl.Fp6E3M2FN, avl.Fp4E2M1FN]


class example_env(avl.Env):

    def test_avl_bf16(self):
        # bfloat16: the exponent range of float32 with an 8 bit significand
        a = avl.BFloat16(2.0)
        b = avl.BFloat16(3.0)
        assert a + b == 5.0
        assert a * b == 6.0
        assert b / a == 1.5
        assert str(a) == "2"                   # ml_dtypes prints without a trailing .0

        # 8 significand bits: 1 + 2^-8 is a tie, and rounds to even
        assert avl.BFloat16(1.0) + 2.0 ** -8 == 1.0
        assert avl.BFloat16(1.0) + 2.0 ** -7 == 1.0078125

        # float32's range
        assert avl.BFloat16(1e38) < avl.BFloat16(np.inf)
        assert avl.BFloat16(1e39).value == np.inf

    def test_avl_fp8(self):
        # OCP FP8 E4M3: no infinities, NaN is S.1111.111, max 448
        a = avl.Fp8E4M3FN(2.0)
        b = avl.Fp8E4M3FN(3.0)
        assert a + b == 5.0
        assert a * b == 6.0
        assert b / a == 1.5
        assert avl.Fp8E4M3FN(448.0) == 448.0          # largest value
        assert np.isnan(avl.Fp8E4M3FN(500.0).value)   # overflow is NaN, there is no inf
        assert np.isnan(avl.Fp8E4M3FN(np.inf).value)
        assert avl.Fp8E4M3FN(0.3) == 0.3125            # 3 bit mantissa: nearest is 1.25 * 2^-2
        assert avl.Fp8E4M3FN(2.0 ** -9) == 2.0 ** -9   # smallest subnormal
        assert avl.Fp8E4M3FN(np.nan) != avl.Fp8E4M3FN(np.nan)

        # OCP FP8 E5M2: IEEE 754 special values
        assert avl.Fp8E5M2(57344.0) == 57344.0         # largest value
        assert avl.Fp8E5M2(1e6).value == np.inf

        # The fnuz formats have no negative zero, and NaN takes its encoding
        z = avl.Fp8E4M3FNUZ(-0.0)
        assert z.to_bits() == 0x00
        z.from_bits(0x80)
        assert np.isnan(z.value)

        # E8M0, the OCP MX block scale, holds only powers of two
        assert avl.Fp8E8M0FNU(3.0) == 4.0
        assert avl.Fp8E8M0FNU(1.0).to_bits() == 127    # bias 127

    def test_avl_fp6_fp4(self):
        # OCP FP6 E2M3 and FP4 E2M1: no infinities or NaN
        assert avl.Fp6E2M3FN(7.5) == 7.5               # largest value
        assert avl.Fp6E2M3FN(-7.5).to_bits() == 0x3f

        a = avl.Fp4E2M1FN(1.5)
        b = avl.Fp4E2M1FN(2.0)
        assert (a + b).value == 4.0                    # 3.5 is a tie between 3 and 4, and rounds to even
        assert avl.Fp4E2M1FN(6.0).to_bits() == 0x7
        assert avl.Fp4E2M1FN(-6.0).to_bits() == 0xf

    def test_avl_encodings(self):
        # Every encoding of every narrow format reads back the same, NaN apart
        for cls in NARROW:
            v = cls(0.0)
            for code in range(1 << v.width):
                v.from_bits(code)
                assert np.isnan(v.value) or v.to_bits() == code

    def __init__(self, name, parent):
        super().__init__(name, parent)

        self.test_avl_bf16()

        self.test_avl_fp8()

        self.test_avl_fp6_fp4()

        self.test_avl_encodings()

        # Variables for testing HDL interaction, each written to a field of its own width
        self.bf16 = avl.BFloat16(0.0)
        self.fp8_e4m3 = avl.Fp8E4M3FN(0.0)
        self.fp8_e5m2 = avl.Fp8E5M2(0.0)
        self.fp6_e2m3 = avl.Fp6E2M3FN(0.0)
        self.fp4_e2m1 = avl.Fp4E2M1FN(0.0)
        self.scale = avl.Fp8E8M0FNU(1.0)


@cocotb.test
async def test(dut):
    e = example_env("env", None)

    await Timer(100, unit="ns")

    values = {"bf16": 3.140625, "fp8_e4m3": -0.3125, "fp8_e5m2": 384.0,
              "fp6_e2m3": 1.125, "fp4_e2m1": -3.0, "scale": 2.0 ** -20}

    for name, value in values.items():
        v = getattr(e, name)
        v.value = value
        assert v == value
        getattr(dut, name).value = v.to_bits()

    await Timer(100, unit="ns")

    # Read back and check
    for name in values:
        v = getattr(e, name)
        r = type(v)(0.0)
        r.from_bits(getattr(dut, name).value)
        assert r == v
