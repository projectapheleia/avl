# Copyright 2024 Apheleia
#
# Description:
# Apheleia Verification Library Variable Class

from __future__ import annotations

import random
import warnings
from functools import cache
from typing import Any

from ._lazy import lazy_import
from ._random import urandom_range
from .var import Var

np = lazy_import("numpy")
ml_dtypes = lazy_import("ml_dtypes")
z3 = lazy_import("z3")


@cache
def _fp_sort_(ebits: int, sbits: int) -> Any:
    """
    Return the Z3 floating point sort with the given exponent and significand widths.

    Built on first use, so that importing avl does not import z3.

    :param ebits: Number of exponent bits.
    :type ebits: int
    :param sbits: Number of significand bits.
    :type sbits: int
    :return: The Z3 FP sort.
    :rtype: z3.FPSortRef
    """
    return z3.FPSort(ebits, sbits)


@cache
def _np_type_(name: str) -> Any:
    """
    Return a numpy scalar type by name.

    Resolved on first use and cached, so that defining these classes costs
    nothing and imports neither numpy nor ml_dtypes. Names numpy does not have,
    such as "bfloat16" or "float8_e4m3fn", are taken from ml_dtypes, which
    registers them as numpy types.

    :param name: The scalar type name, for example "float32" or "float8_e4m3fn".
    :type name: str
    :return: The scalar type.
    :rtype: type
    """
    t = getattr(np, name, None)
    return t if t is not None else getattr(ml_dtypes, name)

class _Finfo:
    """
    A class constant read from ``ml_dtypes.finfo`` of the class's ``_value_dtype_``.

    Read on first use, so that defining the class imports neither numpy nor
    ml_dtypes, and then stored on the class in place of this descriptor, so
    every later read is an ordinary attribute lookup. ``Fp16.__init_subclass__``
    gives every subclass descriptors of its own, so a value stored on one class
    is never inherited by another.
    """

    def __init__(self, name: str, read: Any) -> None:
        """
        :param name: The attribute name.
        :type name: str
        :param read: Called with the finfo and the scalar type, returns the value.
        :type read: Callable
        """
        self._name_ = name
        self._read_ = read

    def __get__(self, obj: Any, cls: type) -> Any:
        dtype = _np_type_(cls._value_dtype_)
        value = self._read_(ml_dtypes.finfo(dtype), dtype)
        setattr(cls, self._name_, value)
        return value


_FINFO_ = (
    _Finfo("width", lambda info, dtype: int(info.bits)),
    _Finfo("_max_", lambda info, dtype: float(info.max)),
    _Finfo("_fp_ebits_", lambda info, dtype: int(info.nexp)),
    _Finfo("_fp_sbits_", lambda info, dtype: int(info.nmant) + 1),
    _Finfo("_bits_dtype_", lambda info, dtype: f"uint{np.dtype(dtype).itemsize * 8}"),
)
"""The constants every floating point class reads from ``ml_dtypes.finfo``:

- ``width``: width of the encoding in bits;
- ``_max_``: largest finite value. A cast only has to suppress numpy's overflow
  warning when the value falls outside it;
- ``_fp_ebits_`` and ``_fp_sbits_``: exponent and significand bits of the Z3
  floating point sort;
- ``_bits_dtype_``: name of the numpy unsigned integer type the encoding is
  held in, used by ``to_bits`` and ``from_bits``.
"""


class Fp16(Var):
    """Half precision floating point variable."""

    # Everything that is fixed for the type lives on the class, so constructing
    # a variable stores only its value. A subclass names its type in
    # _value_dtype_; everything else is read from ml_dtypes.finfo, see _FINFO_.

    _value_dtype_ = "float16"
    """Name of the scalar type values are held as. Held as a name so that
    defining the class imports neither numpy nor ml_dtypes; ``_np_type_``
    resolves it.
    """

    _bit_clause_cache_ = None
    """Randomization clauses over the IEEE bit pattern, keyed and armed as in
    ``Logic._bit_clause_cache_``.
    """

    def __init_subclass__(cls, **kwargs: Any) -> None:
        """
        Give the subclass its own descriptors for the constants read from
        ml_dtypes.finfo, unless it sets them itself.
        """
        super().__init_subclass__(**kwargs)
        for d in _FINFO_:
            if d._name_ not in cls.__dict__:
                setattr(cls, d._name_, d)

    def _cast_(self, other: Any) -> Any:
        """
        Cast the other value to the type of this variable's value.

        :param other: The value to cast.
        :type other: Any
        :return: The casted value.
        :rtype: Any
        """
        v = other.value if isinstance(other, type(self)) else other
        cast = _np_type_(self._value_dtype_)

        if isinstance(v, int | float | np.number):
            # numpy only warns when the value does not fit the target type, so
            # only pay for suppressing that warning when it can actually happen.
            if -self._max_ <= v <= self._max_:
                return cast(v)
        elif isinstance(v, z3.BitVecNumRef):
            # Z3 hands back a bit vector during randomization.
            return _np_type_(self._bits_dtype_)(v.as_long()).view(cast)

        with warnings.catch_warnings():
            warnings.filterwarnings("ignore", category=RuntimeWarning, message="overflow encountered in cast")
            return cast(v)

    def _range_(self) -> tuple[float, float]:
        """
        Get the range of values that can be represented by this variable.

        :return: A tuple containing the minimum and maximum values.
        :rtype: tuple[int, int]
        """
        return (-self._max_, self._max_)

    def _z3_(self) -> z3.FP:
        """
        Get the Z3 representation of the variable.

        :return: The Z3 FP representation of the variable.
        :rtype: FP
        """
        return z3.FP(f"{self._idx_}", self._z3_sort_())

    def _z3_sort_(self) -> z3.FPSortRef:
        """
        The Z3 floating point sort the variable is solved in.

        :return: The sort.
        :rtype: z3.FPSortRef
        """
        return _fp_sort_(self._fp_ebits_, self._fp_sbits_)

    def _z3_bits_(self) -> z3.BitVecRef:
        """
        The Z3 bit vector holding this variable's IEEE bit pattern in its Z3 sort.

        Randomization draws over the bit pattern rather than over the float.

        :return: The bit vector.
        :rtype: z3.BitVecRef
        """
        sort = self._z3_sort_()
        return z3.BitVec(f"{self._idx_}", sort.ebits() + sort.sbits())

    def _apply_constraints_(self, solver : z3.Optimize) -> None:
        """
        Apply the constraints to the solver.

        Ties the float to the bit vector holding its IEEE pattern and rules out
        NaN and the infinities. Randomization is applied separately, by
        _apply_randomization_, which draws over that same bit vector.

        :param solver: The optimization solver to apply the constraints to.
        :type solver: Optimize
        :param add_randomization: Add constraints for randomization
        :type add_randomization: bool
        """

        Var._apply_constraints_(self, solver)

        bits = self._z3_bits_()
        solver.add(z3.Not(z3.fpIsNaN(self._rand_)))
        solver.add(z3.Not(z3.fpIsInf(self._rand_)))
        solver.add(self._rand_ == z3.fpBVToFP(bits, self._z3_sort_()))

    def _apply_randomization_(self, solver : z3.Optimize,
                              free_bits : list[int]|None = None) -> None:
        """
        Add the soft constraints that spread this variable over its legal values.

        The draw is made over the IEEE bit pattern rather than over the float.
        Object._free_bits_ examines only variables whose Z3 representation is a bit
        vector, and this one's is a float, so nothing is worked out for it and every
        bit gets asked about.

        :param solver: The optimization solver to apply the constraints to.
        :type solver: Optimize
        :param free_bits: Always None here, see above.
        :type free_bits: list[int], optional
        """
        bits = self._z3_bits_()
        size = bits.size()

        # One draw for the whole variable. A randint per bit costs an order of
        # magnitude more for exactly the same randomness.
        drawn = random.getrandbits(size)
        clauses = self._bit_clause_cache_
        positions = range(size) if free_bits is None else free_bits

        if clauses is None:
            # First randomization of this variable. Build the clauses without
            # keeping them, and arm the cache for a second one.
            self._bit_clause_cache_ = {}
            for b in positions:
                solver.add_soft(z3.Extract(b, b, bits) == ((drawn >> b) & 1), weight=100)
            return

        for b in positions:
            value = (drawn >> b) & 1
            key = b << 1 | value
            clause = clauses.get(key)
            if clause is None:
                clause = clauses[key] = z3.Extract(b, b, bits) == value
            solver.add_soft(clause, weight=100)

    def _random_value_(self, bounds: tuple[float, float]|None = None) -> np.float16:
        """
        Randomize the value of the variable.

        :param bounds: Optional bounds for the random value.
        :type bounds: tuple[float, float], optional
        :return: A random float value within the specified bounds or the maximum value.
        :rtype: float
        """
        if bounds is None:
            bounds = self._range_()
        x = np.random.uniform(min(bounds), max(bounds))
        return self._cast_(x)

    def to_bits(self) -> int:
        """
        Get the raw representation of the variable.

        :return: The raw value.
        :rtype: float
        """
        return int(self.value.view(_np_type_(self._bits_dtype_)))

    def from_bits(self, raw: int) -> None:
        """
        Convert the raw representation back to a float.

        :param raw: The raw value.
        :type raw: int
        """
        self.value = _np_type_(self._bits_dtype_)(int(raw)).view(type(self.value))

    # Bitwise
    def __and__(self, _): raise NotImplementedError("Bitwise operations are not supported for floating-point variables.")
    def __or__(self, _): raise NotImplementedError("Bitwise operations are not supported for floating-point variables.")
    def __xor__(self, _): raise NotImplementedError("Bitwise operations are not supported for floating-point variables.")
    def __lshift__(self, _): raise NotImplementedError("Bitwise operations are not supported for floating-point variables.")
    def __rshift__(self, _): raise NotImplementedError("Bitwise operations are not supported for floating-point variables.")
    def __iand__(self, _): raise NotImplementedError("Bitwise operations are not supported for floating-point variables.")
    def __ior__(self, _): raise NotImplementedError("Bitwise operations are not supported for floating-point variables.")
    def __ixor__(self, _): raise NotImplementedError("Bitwise operations are not supported for floating-point variables.")
    def __ilshift__(self, _): raise NotImplementedError("Bitwise operations are not supported for floating-point variables.")
    def __irshift__(self, _): raise NotImplementedError("Bitwise operations are not supported for floating-point variables.")
    def __rand__(self, _): raise NotImplementedError("Bitwise operations are not supported for floating-point variables.")
    def __ror__(self, _): raise NotImplementedError("Bitwise operations are not supported for floating-point variables.")
    def __rxor__(self, _): raise NotImplementedError("Bitwise operations are not supported for floating-point variables.")
    def __rlshift__(self, _): raise NotImplementedError("Bitwise operations are not supported for floating-point variables.")
    def __rrshift__(self, _): raise NotImplementedError("Bitwise operations are not supported for floating-point variables.")

    # Comparison - need to override to handle NaN and other cases
    def __eq__(self, other):
        other_val = self._cast_(other)
        return not (np.isnan(self.value) or np.isnan(other_val)) and self.value == other_val

    def __ne__(self, other):
        other_val = self._cast_(other)
        return np.isnan(self.value) or np.isnan(other_val) or self.value != other_val

    def __lt__(self, other):
        other_val = self._cast_(other)
        return not (np.isnan(self.value) or np.isnan(other_val)) and self.value < other_val

    def __le__(self, other):
        other_val = self._cast_(other)
        return not (np.isnan(self.value) or np.isnan(other_val)) and self.value <= other_val

    def __gt__(self, other):
        other_val = self._cast_(other)
        return not (np.isnan(self.value) or np.isnan(other_val)) and self.value > other_val

    def __ge__(self, other):
        other_val = self._cast_(other)
        return not (np.isnan(self.value) or np.isnan(other_val)) and self.value >= other_val

# Fp16's own constants; __init_subclass__ gives each subclass its own.
for _d in _FINFO_:
    setattr(Fp16, _d._name_, _d)


class Fp32(Fp16):
    """Single precision floating point variable."""

    _value_dtype_ = "float32"
    """Name of the scalar type values are held as."""


class Fp64(Fp16):
    """Double precision floating point variable."""

    _value_dtype_ = "float64"
    """Name of the scalar type values are held as."""

    def _range_(self) -> tuple[float, float]:
        """
        Get the range of values that can be represented by this variable.

        :return: A tuple containing the minimum and maximum values.
        :rtype: tuple[float, float]
        """
        return (-1e100, 1e100) # Reduced to allow randomization


class BFloat16(Fp16):
    """Brain floating point variable: float32's 8 bit exponent with a 7 bit
    mantissa. Values, rounding and arithmetic are ml_dtypes' ``bfloat16``.
    """

    _value_dtype_ = "bfloat16"
    """Name of the ml_dtypes scalar type values are held as."""


class _NarrowFormat:
    """
    What randomization needs to know about one narrow floating point format.

    Everything is read from ml_dtypes: the value of every encoding, and from
    those the range and the values below the smallest normal. Nothing here is
    computed by AVL.
    """

    __slots__ = ("dtype", "sort", "padding", "lo", "hi", "normal", "small", "values", "_rounding_")

    def __init__(self, name: str) -> None:
        """
        :param name: The ml_dtypes scalar type name, for example "float8_e4m3fn".
        :type name: str
        """
        dtype = _np_type_(name)
        info = ml_dtypes.finfo(dtype)

        self.dtype = dtype
        """The ml_dtypes scalar type."""

        self._rounding_ = None
        """Rounding from float32 to the format, as a Z3 term over a placeholder
        float32 constant. Built the first time a constraint does arithmetic."""

        # The value of every encoding, decoded by ml_dtypes.
        codes = np.arange(1 << info.bits, dtype=np.uint8).view(dtype)
        values = codes.astype(np.float64)
        finite = np.isfinite(values)

        precision = int(info.nmant) + 1

        self.sort = z3.FPSort(int(info.nexp) + 2, max(precision, 3))
        """Native Z3 sort the variable is solved in: the format's precision
        with two more exponent bits, so that every value of the format is a
        value of the sort. Z3 needs at least 3 significand bits.
        """

        self.padding = self.sort.sbits() - precision
        """Significand bits of the sort below the format's precision, held at
        zero."""

        self.lo = z3.FPVal(float(values[finite].min()), self.sort)
        """Smallest value of the format: -max, or the smallest positive value
        for an unsigned format."""

        self.hi = z3.FPVal(float(values[finite].max()), self.sort)
        """Largest value of the format."""

        self.normal = z3.FPVal(float(info.smallest_normal), self.sort)
        """Smallest normal magnitude. Above it, a value of the sort in range
        is a value of the format."""

        small = {(float(v), bool(np.signbit(v))): v for v in values[finite] if abs(v) < info.smallest_normal}
        self.small = [z3.FPVal(float(v), self.sort) for v in small.values()]
        """The format's values below the smallest normal, signed zeros kept
        apart. The sort has finer subnormals than the format, so these are
        listed rather than described."""

        self.values = np.sort(values[finite])
        """Every finite value of the format, one per encoding, for drawing a
        value without the solver."""

    def value(self, v: float) -> z3.FPRef:
        """
        A value of the format as a value of the sort.

        :param v: A value of the format, NaN and the infinities included.
        :type v: float
        :return: The Z3 value.
        :rtype: z3.FPRef
        """
        return z3.fpNaN(self.sort) if v != v else z3.FPVal(v, self.sort)

    def constant(self, v: Any) -> z3.FPRef:
        """
        A number in a constraint, rounded to the format by ml_dtypes, as numpy
        does with a Python number in an expression with a variable.

        :param v: The number.
        :type v: Any
        :return: The rounded value, as a value of the sort.
        :rtype: z3.FPRef
        """
        return self.value(float(self.dtype(v)))

    def round(self, y: z3.FPRef) -> z3.FPRef:
        """
        Round a float32 term to the format, as ml_dtypes does.

        :param y: A float32 term.
        :type y: z3.FPRef
        :return: The rounded value, as a term of the sort.
        :rtype: z3.FPRef
        """
        if self._rounding_ is None:
            arg = z3.FP("_avl_round_", z3.Float32())
            self._rounding_ = (arg, self._rounding_term_(arg))
        arg, term = self._rounding_
        return z3.substitute(term, (arg, y))

    def _rounding_term_(self, y: z3.FPRef) -> z3.FPRef:
        """
        Build the rounding from float32 to the format.

        Rounding is a step function of the float32 value: each run of float32
        values gives one encoding. Where each run starts is found by asking
        ml_dtypes to round float32 values, searching over their bit patterns,
        so the steps are ml_dtypes' own. The term picks the step by comparing
        the magnitude of ``y`` with where each starts.

        :param y: The float32 term to round.
        :type y: z3.FPRef
        :return: The rounded value, as a term of the sort.
        :rtype: z3.FPRef
        """
        def out(key: Any) -> z3.FPRef:
            return self.value(float("nan") if key is None else float(np.uint8(key).view(self.dtype)))

        def pick(steps: list, mag: z3.BitVecRef) -> z3.FPRef:
            # mag is a magnitude's bit pattern: for magnitudes, unsigned order
            # of the bit patterns is the order of the values.
            if len(steps) == 1:
                return out(steps[0][1])
            mid = len(steps) // 2
            return z3.If(z3.ULT(mag, steps[mid][0]), pick(steps[:mid], mag), pick(steps[mid:], mag))

        # Z3 has one NaN; float32 arithmetic gives the CPU's default NaN, whose
        # sign differs between CPUs. A format with no NaN rounds NaN to a zero
        # signed by it, so take what ml_dtypes makes of this CPU's NaN.
        with np.errstate(invalid="ignore"):
            nan = (np.float32(0) / np.float32(0)).astype(self.dtype)
        nan_key = None if np.isnan(nan) else int(np.array(nan).view(np.uint8))

        mag = z3.Extract(30, 0, z3.fpToIEEEBV(y))
        return z3.If(z3.fpIsNaN(y), out(nan_key),
                     z3.If(z3.fpIsNegative(y),
                           pick(_rounding_steps_(self.dtype, 0x80000000), mag),
                           pick(_rounding_steps_(self.dtype, 0), mag)))


_F32_INF_ = 0x7f800000
"""Bit pattern of float32 infinity: the largest float32 magnitude."""


def _rounding_steps_(dtype: Any, sign: int) -> list[tuple[int, int|None]]:
    """
    Where ml_dtypes' rounding from float32 to a format changes encoding, for
    float32 values of one sign.

    Between two neighbouring anchors - zero, the float32 bit pattern of each
    value of the format of that sign, and infinity - the encoding changes at
    most once, so a bisection over the bit patterns between them finds where.
    Only bit patterns are compared and halved; every rounding is ml_dtypes'.

    :param dtype: The ml_dtypes scalar type.
    :type dtype: type
    :param sign: 0 for positive values, 0x80000000 for negative.
    :type sign: int
    :return: (magnitude bit pattern where a step starts, its encoding or None
        for NaN), in increasing order, the first starting at zero.
    :rtype: list[tuple[int, int | None]]
    """
    def key(bits: int) -> int|None:
        out = np.uint32(sign | bits).view(np.float32).astype(dtype)
        return None if np.isnan(out) else int(out.view(np.uint8))

    values = np.arange(1 << ml_dtypes.finfo(dtype).bits, dtype=np.uint8).view(dtype).astype(np.float32)
    of_sign = np.isfinite(values) & (np.signbit(values) == bool(sign))
    anchors = sorted({0, _F32_INF_, *(int(b) & 0x7fffffff for b in values[of_sign].view(np.uint32))})

    steps = [(0, key(0))]
    for lo, hi in zip(anchors, anchors[1:], strict=False):
        k = key(lo)
        if key(hi) == k:
            continue
        while hi - lo > 1:
            mid = (lo + hi) // 2
            if key(mid) == k:
                lo = mid
            else:
                hi = mid
        steps.append((hi, key(hi)))
    return steps


class _NarrowExpr(z3.FPRef):
    """
    A variable of a narrow format, or a value computed from one, inside a
    constraint.

    Held in the sort the format is solved in. Operators give the constraint the
    meaning the same expression has in Python on AVL variables: a number is
    rounded to the format by ml_dtypes first, arithmetic is done in float32 and
    rounded once to the format, as ml_dtypes does it, and comparisons follow
    IEEE 754, so that NaN equals nothing and -0 equals 0.
    """

    def __init__(self, term: z3.FPRef, fmt: _NarrowFormat) -> None:
        """
        :param term: The term, of the format's sort.
        :type term: z3.FPRef
        :param fmt: The format.
        :type fmt: _NarrowFormat
        """
        super().__init__(term.as_ast(), term.ctx)
        self._fmt_ = fmt

    def _operand_(self, other: Any) -> Any:
        """
        The other operand as a term of the format's sort.

        :param other: A number, or a term of the same format.
        :type other: Any
        :return: The term.
        :rtype: Any
        :raises TypeError: If the other operand is a different narrow format.
        """
        if isinstance(other, _NarrowExpr):
            if other._fmt_ is not self._fmt_:
                raise TypeError("A constraint cannot combine two different narrow floating point formats")
            return other
        if isinstance(other, int | float | np.generic):
            return self._fmt_.constant(other)
        return other

    def _arith_(self, op: Any, a: Any, b: Any) -> _NarrowExpr:
        """
        ``a op b`` as ml_dtypes computes it: in float32, rounded to the format.

        :param op: The Z3 operation, for example ``z3.fpAdd``.
        :type op: Callable
        :param a: The left operand, of the format's sort.
        :type a: z3.FPRef
        :param b: The right operand, of the format's sort.
        :type b: z3.FPRef
        :return: The result.
        :rtype: _NarrowExpr
        """
        f32 = z3.Float32()
        y = op(z3.RNE(), z3.fpToFP(z3.RNE(), a, f32), z3.fpToFP(z3.RNE(), b, f32))
        return _NarrowExpr(self._fmt_.round(y), self._fmt_)

    __hash__ = z3.FPRef.__hash__

    def __eq__(self, other): return z3.fpEQ(self, self._operand_(other))
    def __ne__(self, other): return z3.Not(z3.fpEQ(self, self._operand_(other)))
    def __lt__(self, other): return z3.fpLT(self, self._operand_(other))
    def __le__(self, other): return z3.fpLEQ(self, self._operand_(other))
    def __gt__(self, other): return z3.fpGT(self, self._operand_(other))
    def __ge__(self, other): return z3.fpGEQ(self, self._operand_(other))

    def __add__(self, other): return self._arith_(z3.fpAdd, self, self._operand_(other))
    def __radd__(self, other): return self._arith_(z3.fpAdd, self._operand_(other), self)
    def __sub__(self, other): return self._arith_(z3.fpSub, self, self._operand_(other))
    def __rsub__(self, other): return self._arith_(z3.fpSub, self._operand_(other), self)
    def __mul__(self, other): return self._arith_(z3.fpMul, self, self._operand_(other))
    def __rmul__(self, other): return self._arith_(z3.fpMul, self._operand_(other), self)
    def __truediv__(self, other): return self._arith_(z3.fpDiv, self, self._operand_(other))
    def __rtruediv__(self, other): return self._arith_(z3.fpDiv, self._operand_(other), self)

    def __neg__(self):
        y = z3.fpNeg(z3.fpToFP(z3.RNE(), self, z3.Float32()))
        return _NarrowExpr(self._fmt_.round(y), self._fmt_)

    def __pos__(self):
        return self

    def _unsupported_(self, *_):
        raise NotImplementedError("Only +, -, *, / and comparisons are supported on narrow floating point formats in constraints")

    __mod__ = __rmod__ = __pow__ = __rpow__ = _unsupported_


@cache
def _narrow_format_(name: str) -> _NarrowFormat:
    """
    Return the narrow format record for an ml_dtypes type, built on first use.

    :param name: The ml_dtypes scalar type name.
    :type name: str
    :return: The format record.
    :rtype: _NarrowFormat
    """
    return _NarrowFormat(name)


class _NarrowFp(Fp16):
    """
    Base class of the floating point formats narrower than 16 bits.

    Values, rounding and arithmetic are those of the ml_dtypes scalar type
    named by ``_value_dtype_``.

    Z3 has no sort for most of these formats: their special values, bias or
    sign differ from IEEE 754. The variable is solved instead in a native Z3
    sort wide enough to hold every value of the format, with constraints that
    allow only the format's own values. The solution is then cast to the format
    by ml_dtypes, which leaves it unchanged.
    """

    def _format_(self) -> _NarrowFormat:
        """
        :return: This format's record.
        :rtype: _NarrowFormat
        """
        return _narrow_format_(self._value_dtype_)

    def _cast_(self, other: Any) -> Any:
        """
        Cast the other value to the format, rounding as ml_dtypes does.

        :param other: The value to cast.
        :type other: Any
        :return: The casted value.
        :rtype: Any
        """
        v = other.value if isinstance(other, Var) else other
        cast = _np_type_(self._value_dtype_)

        if not isinstance(v, int | float | np.generic) and isinstance(v, z3.BitVecNumRef):
            # Z3 hands back the bit pattern of the wider sort during
            # randomization; Z3 decodes it.
            fp = z3.simplify(z3.fpBVToFP(v, self._format_().sort))
            if fp.isZero():
                v = -0.0 if fp.isNegative() else 0.0
            else:
                v = float(z3.simplify(z3.fpToReal(fp)).as_fraction())

        return cast(v)

    def _range_(self) -> tuple[float, float]:
        """
        Get the range of values that can be represented by this variable.

        :return: A tuple containing the minimum and maximum values.
        :rtype: tuple[float, float]
        """
        values = self._format_().values
        return (float(values[0]), float(values[-1]))

    def _z3_sort_(self) -> z3.FPSortRef:
        """
        The native Z3 sort the variable is solved in.

        :return: The sort.
        :rtype: z3.FPSortRef
        """
        return self._format_().sort

    def _z3_(self) -> _NarrowExpr:
        """
        Get the Z3 representation of the variable, as constraints see it.

        :return: The variable, with the format's constants, arithmetic and
            comparisons.
        :rtype: _NarrowExpr
        """
        fmt = self._format_()
        return _NarrowExpr(z3.FP(f"{self._idx_}", fmt.sort), fmt)

    def _apply_constraints_(self, solver: z3.Optimize) -> None:
        """
        Apply the constraints to the solver.

        Ties the float to the bit vector randomization draws over, and allows
        only values of the format: within its range, and below its smallest
        normal only the values it holds there. The range also rules out NaN and
        the infinities.

        :param solver: The optimization solver to apply the constraints to.
        :type solver: Optimize
        """
        Var._apply_constraints_(self, solver)

        fmt = self._format_()
        x = z3.FP(f"{self._idx_}", fmt.sort)   # the plain term: these ties are exact, not IEEE comparisons
        bits = self._z3_bits_()
        solver.add(x == z3.fpBVToFP(bits, fmt.sort))
        solver.add(x >= fmt.lo, x <= fmt.hi)
        solver.add(z3.Or(z3.fpAbs(x) >= fmt.normal, *[x == v for v in fmt.small]))
        if fmt.padding:
            solver.add(z3.Extract(fmt.padding - 1, 0, bits) == 0)

    def _random_value_(self, bounds: tuple[float, float]|None = None) -> Any:
        """
        Draw a value without the solver: one encoding, uniformly, from those
        whose value is within the bounds.

        :param bounds: Optional bounds for the random value.
        :type bounds: tuple[float, float], optional
        :return: A random value of the format.
        :rtype: Any
        :raises ValueError: If the format has no value within the bounds.
        """
        values = self._format_().values
        if bounds is not None:
            values = values[(values >= min(bounds)) & (values <= max(bounds))]
            if not len(values):
                raise ValueError(f"{type(self).__name__} has no value within {bounds}")
        return self._cast_(values[urandom_range(0, len(values) - 1)])

    def to_bits(self) -> int:
        """
        Get the encoding of the value, in the low ``width`` bits.

        :return: The encoding.
        :rtype: int
        """
        return int(self.value.view(_np_type_(self._bits_dtype_)))

    def from_bits(self, raw: int) -> None:
        """
        Set the value from its encoding.

        :param raw: The encoding, in the low ``width`` bits.
        :type raw: int
        :raises ValueError: If the encoding is wider than the format.
        """
        raw = int(raw)
        if not 0 <= raw < 1 << self.width:
            raise ValueError(f"{raw:#x} is not a {self.width} bit encoding")
        self.value = _np_type_(self._bits_dtype_)(raw).view(_np_type_(self._value_dtype_))


def _narrow_(name: str, dtype: str, doc: str) -> type:
    """
    Define the variable class of one narrow ml_dtypes format.

    :param name: The class name.
    :type name: str
    :param dtype: The ml_dtypes scalar type name.
    :type dtype: str
    :param doc: The class docstring.
    :type doc: str
    :return: The class.
    :rtype: type
    """
    return type(name, (_NarrowFp,), {"__doc__": doc, "__module__": __name__, "_value_dtype_": dtype})


Fp8E4M3FN = _narrow_("Fp8E4M3FN", "float8_e4m3fn",
    "OCP FP8 E4M3: 4 bit exponent, 3 bit mantissa, bias 7. No infinities; NaN is S.1111.111; max 448.")
Fp8E5M2 = _narrow_("Fp8E5M2", "float8_e5m2",
    "OCP FP8 E5M2: 5 bit exponent, 2 bit mantissa, bias 15, IEEE 754 special values; max 57344.")
Fp8E4M3 = _narrow_("Fp8E4M3", "float8_e4m3",
    "FP8 E4M3 with IEEE 754 special values: 4 bit exponent, 3 bit mantissa, bias 7; max 240.")
Fp8E3M4 = _narrow_("Fp8E3M4", "float8_e3m4",
    "FP8 E3M4 with IEEE 754 special values: 3 bit exponent, 4 bit mantissa, bias 3; max 15.5.")
Fp8E4M3FNUZ = _narrow_("Fp8E4M3FNUZ", "float8_e4m3fnuz",
    "FP8 E4M3, bias 8. No infinities and no negative zero; NaN is 0x80; max 240.")
Fp8E5M2FNUZ = _narrow_("Fp8E5M2FNUZ", "float8_e5m2fnuz",
    "FP8 E5M2, bias 16. No infinities and no negative zero; NaN is 0x80; max 57344.")
Fp8E4M3B11FNUZ = _narrow_("Fp8E4M3B11FNUZ", "float8_e4m3b11fnuz",
    "FP8 E4M3, bias 11. No infinities and no negative zero; NaN is 0x80; max 30.")
Fp8E5M3FNU = _narrow_("Fp8E5M3FNU", "float8_e5m3fnu",
    "Unsigned FP8: 5 bit exponent, 3 bit mantissa, bias 15. No infinities; NaN is 0xff; max 114688.")
Fp8E8M0FNU = _narrow_("Fp8E8M0FNU", "float8_e8m0fnu",
    "OCP MX scale E8M0: unsigned powers of two, 2^-127 to 2^127. No zero; NaN is 0xff.")
Fp6E2M3FN = _narrow_("Fp6E2M3FN", "float6_e2m3fn",
    "OCP FP6 E2M3: 2 bit exponent, 3 bit mantissa, bias 1. No infinities or NaN; max 7.5.")
Fp6E3M2FN = _narrow_("Fp6E3M2FN", "float6_e3m2fn",
    "OCP FP6 E3M2: 3 bit exponent, 2 bit mantissa, bias 3. No infinities or NaN; max 28.")
Fp4E2M1FN = _narrow_("Fp4E2M1FN", "float4_e2m1fn",
    "OCP FP4 E2M1: 2 bit exponent, 1 bit mantissa, bias 1. No infinities or NaN; max 6.")


Half = Fp16
Float = Fp32
Double = Fp64
BF16 = BFloat16

__all__ = ["Fp16", "Fp32", "Fp64", "Half", "Float", "Double", "BFloat16", "BF16",
           "Fp8E4M3FN", "Fp8E5M2", "Fp8E4M3", "Fp8E3M4", "Fp8E4M3FNUZ", "Fp8E5M2FNUZ",
           "Fp8E4M3B11FNUZ", "Fp8E5M3FNU", "Fp8E8M0FNU", "Fp6E2M3FN", "Fp6E3M2FN", "Fp4E2M1FN"]
