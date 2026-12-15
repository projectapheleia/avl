.. _variable_types:

Variable Types
==============

AVL provides a number of variable types more appropriate for HDL design than \
the standard Python types.

- Python lacks 4-state supports. As such all cocotb and AVL variables are 2-state.

- Python lacks width support for integers. AVL adds native width and sign support including half, single and double precision floating point numbers.


+----------------------+--------------+--------------------------+
| System Verilog Type  | Python Type  | AVL Variable             |
+======================+==============+==========================+
| shortint             | int          | avl.Int16                |
+----------------------+--------------+--------------------------+
| int                  | int          | avl.Int32                |
+----------------------+--------------+--------------------------+
| longint              | int          | avl.Int64                |
+----------------------+--------------+--------------------------+
| byte                 | int          | avl.Byte / avl.Int8      |
+----------------------+--------------+--------------------------+
| bit                  | bool         | avl.Logic / avl.Bool     |
+----------------------+--------------+--------------------------+
| logic                | int          | avl.Logic / avl.Unit8 /  |
+----------------------+--------------+ avl.Uint16 / avl.Uint32 /|
| reg                  | int          | avl.Uint64               |
+----------------------+--------------+--------------------------+
| integer              | int          | avl.Int / avl.Int32      |
+----------------------+--------------+--------------------------+
| time                 | int          | avl.Int64                |
+----------------------+--------------+--------------------------+
| real                 | float        | avl.Double / avl.Fp64    |
+----------------------+--------------+--------------------------+
| shortreal            | float        | avl.Float / avl.Fp32     |
+----------------------+--------------+--------------------------+
|                      | float        | avl.Half / avl.Fp16      |
+----------------------+--------------+--------------------------+
| string               | str          | str                      |
+----------------------+--------------+--------------------------+
| enum                 | Enum         | avl.Enum                 |
+----------------------+--------------+--------------------------+

Variable Usage
--------------

AVL attempts to make variable usage as close to Python and SystemVerilog as possible.

All AVL variable types inherit from the :doc:`avl.Var </modules/avl._core.var>` base class which provides the magic methods \
to make the variables behave like their Python and SystemVerilog counterparts.

The only exception to this is when attempting to directly update the value of a variable, when the user \
must update the underlying value explicitly.

Unlike python ints avl_vars are mutable, so the user can update the value \
of the variable directly without creating a new handle.
AVL variables can be used in the same way as Python variables, and can be \
used in expressions, assignments, and function calls. This is to allow variables saved for \
lambda functions to be preserved.

:doc:`avl.Logic </modules/avl._core.logic>` objects are unsigned and support constraints usings \
bitwise operations. However, due to this they can be slower to randomize than \
:doc:`avl.Int </modules/avl._core.int>` and :doc:`avl.Uint </modules/avl._core.uint>` objects which \
only support arithmetic constraints.

:doc:`avl.Logic </modules/avl._core.logic>` and its children (i.e. :doc:`avl.Uint </modules/avl._core.uint>`, \
:doc:`avl.Int </modules/avl._core.int>` and :doc:`avl.Bool </modules/avl._core.bool>`) all support bit slice access with the following constraints:

- Single-index slices are supported, e.g. ``myvar[31]`` will return bit 31 of ``myvar``.
- Slice indexes follow the same rule as for strings and lists: ``myvar[0:8]`` will access **bits 0 to 7** of ``myvar``.
- Slice indexes must always be positive.
- SystemVerilog-like accesses where the greater index is first (e.g. ``myvar[8:0]``), are not supported.
- Steps (e.g. ``myvar[0:8:1]``) are not supported.

Integer / Logic Example
-----------------------
.. literalinclude:: ../../../examples/variables/logic/cocotb/example.py
    :language: python

Float / Real Example
--------------------
.. literalinclude:: ../../../examples/variables/float/cocotb/example.py
    :language: python

Machine Learning Floating Point Formats
---------------------------------------

AVL also supports the narrow floating point formats used in machine learning. They have no
SystemVerilog type of their own, so drive them through a packed struct or a vector of the same width
with ``to_bits()`` and ``from_bits()``.

Values, rounding and arithmetic are those of `ml_dtypes <https://github.com/jax-ml/ml_dtypes>`_, which
adds these formats to numpy as numpy types. AVL does no floating point arithmetic of its own.

Suffixes follow ml_dtypes: ``FN`` has no infinities, ``UZ`` has no negative zero, with NaN at ``0x80``,
and ``U`` is unsigned.

+----------------------+------------------------+------+-----+-----+------+--------+--------------------------------+
| AVL Variable         | ml_dtypes type         | Bits | Exp | Man | Bias | Max    | Special values                 |
+======================+========================+======+=====+=====+======+========+================================+
| avl.BFloat16 /       | bfloat16               | 16   | 8   | 7   | 127  | 3.4e38 | IEEE 754                       |
| avl.BF16             |                        |      |     |     |      |        |                                |
+----------------------+------------------------+------+-----+-----+------+--------+--------------------------------+
| avl.Fp8E4M3FN        | float8_e4m3fn          | 8    | 4   | 3   | 7    | 448    | No inf; NaN S.1111.111         |
+----------------------+------------------------+------+-----+-----+------+--------+--------------------------------+
| avl.Fp8E5M2          | float8_e5m2            | 8    | 5   | 2   | 15   | 57344  | IEEE 754                       |
+----------------------+------------------------+------+-----+-----+------+--------+--------------------------------+
| avl.Fp8E4M3          | float8_e4m3            | 8    | 4   | 3   | 7    | 240    | IEEE 754                       |
+----------------------+------------------------+------+-----+-----+------+--------+--------------------------------+
| avl.Fp8E3M4          | float8_e3m4            | 8    | 3   | 4   | 3    | 15.5   | IEEE 754                       |
+----------------------+------------------------+------+-----+-----+------+--------+--------------------------------+
| avl.Fp8E4M3FNUZ      | float8_e4m3fnuz        | 8    | 4   | 3   | 8    | 240    | No inf or -0; NaN 0x80         |
+----------------------+------------------------+------+-----+-----+------+--------+--------------------------------+
| avl.Fp8E5M2FNUZ      | float8_e5m2fnuz        | 8    | 5   | 2   | 16   | 57344  | No inf or -0; NaN 0x80         |
+----------------------+------------------------+------+-----+-----+------+--------+--------------------------------+
| avl.Fp8E4M3B11FNUZ   | float8_e4m3b11fnuz     | 8    | 4   | 3   | 11   | 30     | No inf or -0; NaN 0x80         |
+----------------------+------------------------+------+-----+-----+------+--------+--------------------------------+
| avl.Fp8E5M3FNU       | float8_e5m3fnu         | 8    | 5   | 3   | 15   | 114688 | Unsigned; no inf; NaN 0xff     |
+----------------------+------------------------+------+-----+-----+------+--------+--------------------------------+
| avl.Fp8E8M0FNU       | float8_e8m0fnu         | 8    | 8   | 0   | 127  | 2^127  | Unsigned powers of two;        |
|                      |                        |      |     |     |      |        | no zero; NaN 0xff              |
+----------------------+------------------------+------+-----+-----+------+--------+--------------------------------+
| avl.Fp6E2M3FN        | float6_e2m3fn          | 6    | 2   | 3   | 1    | 7.5    | No inf or NaN                  |
+----------------------+------------------------+------+-----+-----+------+--------+--------------------------------+
| avl.Fp6E3M2FN        | float6_e3m2fn          | 6    | 3   | 2   | 3    | 28     | No inf or NaN                  |
+----------------------+------------------------+------+-----+-----+------+--------+--------------------------------+
| avl.Fp4E2M1FN        | float4_e2m1fn          | 4    | 2   | 1   | 1    | 6      | No inf or NaN                  |
+----------------------+------------------------+------+-----+-----+------+--------+--------------------------------+

``width`` is the width of the encoding, so 4 for ``avl.Fp4E2M1FN``. ``to_bits()`` returns the encoding in the
low ``width`` bits.

Constraints are written as for the other floating point types. ``avl.BFloat16`` is solved in its own Z3
floating point sort. Most of the narrower formats have no Z3 sort: their special values, bias or sign differ
from IEEE 754. They are solved in a native Z3 sort with the same precision and two more exponent bits,
which holds every value of the format, and constraints allow only the format's own values:

- within the format's range;
- below the format's smallest normal, only the values it holds there.

The solution is then cast to the format by ml_dtypes, which leaves it unchanged. Every limit used in these
constraints is read from ml_dtypes.

A constraint on a narrow format means what the same expression means in Python on AVL variables of that
format:

- a constant is rounded to the format by ml_dtypes first, so for ``avl.Fp4E2M1FN``, ``x == 2.5`` holds
  for ``x`` = 2;
- ``+``, ``-``, ``*``, ``/`` and negation are done in float32 by Z3 and rounded to the format, which is how
  ml_dtypes does them. The rounding from float32 is ml_dtypes' own: where it steps from one encoding to the
  next is found by asking ml_dtypes, once per format;
- comparisons follow IEEE 754: NaN equals nothing and -0 equals 0.

``%`` and ``**`` are not supported on narrow formats in constraints, and a constraint cannot combine two
different narrow formats.

In a format with no NaN, ml_dtypes turns NaN into a signed zero, and the sign follows the NaN. Float32
arithmetic gives the CPU's default NaN for an invalid operation such as 0/0, and its sign differs between
CPUs, so such an operation gives -0 on one machine and 0 on another. A constraint follows the CPU it runs
on, as Python does.

A constraint that only compares solves as fast as one on ``avl.Fp16``. One that does arithmetic costs more:
two to five times the same constraint on ``avl.Fp32``.

Every floating point type, ``avl.Fp16``, ``avl.Fp32`` and ``avl.Fp64`` included, reads its width, range
and Z3 sort from ``ml_dtypes.finfo``: none is entered by hand.

ML Float Example
----------------
.. literalinclude:: ../../../examples/variables/ml_float/cocotb/example.py
    :language: python

ML Float Constraints Example
----------------------------
.. literalinclude:: ../../../examples/constraints/ml_float/cocotb/example.py
    :language: python

Enum Example
------------
.. literalinclude:: ../../../examples/variables/enum/cocotb/example.py
    :language: python
