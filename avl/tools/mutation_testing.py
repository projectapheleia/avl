#!/usr/bin/env python3

# Copyright 2026 Apheleia
#
# Description:
# Apheleia Verification Library Mutation Testing

"""Mutation testing (functional qualification) for AVL.

Mutation testing measures the testbench, not the design. Artificial bugs are
injected into the RTL and the existing tests are re-run against each one. A
mutant the tests still pass is a hole in the verification environment.

Each mutation is written out as a complete, standalone copy of the source
carrying exactly one defect::

    rtl/example_hdl.sv          result = a + b;     the golden source
    mutants/1/example_hdl.sv    result = a - b;     mutant 1
    mutants/2/example_hdl.sv    result = a * b;     mutant 2

Six classes are a single swapped operator: ``arith``, ``bitwise``, ``compare``,
``logical``, ``shift`` and ``unary``. Three more are the slip of a finger rather
than a wrong choice of operator: ``logical_bitwise`` writes ``&&``, ``||`` and
``!`` as ``&``, ``|`` and ``~``, ``bitwise_logical`` is the same slip the other
way, and ``typo`` covers the remaining operators that differ from a neighbour by
one character, ``>>>`` from ``>>`` and ``^`` from ``~^``. These are only offered
where the slip can change the design: a logical operator and its bitwise twin
agree on single bits, so most such sites are no defect at all.

The other fourteen classes rewrite something larger, and reach defects an
operator swap cannot. ``signal`` reads the wrong signal, swapping each reference
for the one signal most like it. ``constant`` gets an integer literal wrong by one, ``case``
exchanges two neighbouring case items or drops one so that its label takes the
default, and ``concat`` exchanges two neighbouring elements of a concatenation. ``pipeline`` gives a registered signal an extra stage so that it
arrives one cycle late - a timing defect rather than a logical one, and the
kind a scoreboard that is loose about when it compares will happily miss. ``sign`` negates the value assigned to a signed
variable, modelling a sign that was dropped or applied the wrong way round.
``statement`` drops a registered assignment so its register holds, ``condition``
holds a branch open and shut, ``operand`` turns a non-commutative operator
around, ``width`` takes a bit off a declaration, ``array_packed`` and
``array_unpacked`` turn a declared range around, and ``blocking`` and
``nonblocking`` swap the two kinds of assignment where the difference can be
seen. ``--list-types`` prints them all with what each one does.

A mutant is ordinary RTL that happens to be wrong, so it builds and runs exactly
like the golden source on any simulator, and the testbench needs no knowledge of
mutation testing at all.

Sites are located with `pyslang <https://pypi.org/project/pyslang/>`_, whose
concrete syntax tree round trips back to the original source byte for byte. The
parser is used only to find the exact source span of each operator, and the
rewrite is a splice over that span, so formatting and comments survive.

Generation also writes ``mutations.html``, a report explaining each mutation in
its source context, and - where `yosys <https://yosyshq.net/yosys/>`_ is
installed - proves that each mutation actually changes the design. A mutant that
behaves identically to the golden source can never be detected by any testbench,
so counting it as a survivor would report a verification hole that is not there.
Those are called out and left out of the score.
"""

from __future__ import annotations

import argparse
import html
import json
import os
import random
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from collections import Counter
from datetime import datetime
from pathlib import Path

# Mutation operators, grouped into the classes selectable with --types.
# Each entry maps a pyslang SyntaxKind to (original operator, mutated operator).
# An empty mutated operator deletes the operator, e.g. "!a" becomes "a".
MUTATIONS = {
    "arith": {
        "AddExpression": ("+", "-"),
        "SubtractExpression": ("-", "+"),
        "MultiplyExpression": ("*", "+"),
        "DivideExpression": ("/", "*"),
        "ModExpression": ("%", "/"),
    },
    "bitwise": {
        "BinaryAndExpression": ("&", "|"),
        "BinaryOrExpression": ("|", "&"),
        "BinaryXorExpression": ("^", "&"),
    },
    "compare": {
        "EqualityExpression": ("==", "!="),
        "InequalityExpression": ("!=", "=="),
        "LessThanExpression": ("<", "<="),
        "LessThanEqualExpression": ("<=", "<"),
        "GreaterThanExpression": (">", ">="),
        "GreaterThanEqualExpression": (">=", ">"),
    },
    "logical": {
        "LogicalAndExpression": ("&&", "||"),
        "LogicalOrExpression": ("||", "&&"),
    },
    "shift": {
        "LogicalShiftLeftExpression": ("<<", ">>"),
        "LogicalShiftRightExpression": (">>", "<<"),
    },
    "unary": {
        "UnaryLogicalNotExpression": ("!", ""),
        "UnaryBitwiseNotExpression": ("~", ""),
    },
    "logical_bitwise": {
        "LogicalAndExpression": ("&&", "&"),
        "LogicalOrExpression": ("||", "|"),
        "UnaryLogicalNotExpression": ("!", "~"),
    },
    "bitwise_logical": {
        "BinaryAndExpression": ("&", "&&"),
        "BinaryOrExpression": ("|", "||"),
        "UnaryBitwiseNotExpression": ("~", "!"),
    },
    "typo": {
        "ArithmeticShiftRightExpression": (">>>", ">>"),
        "LogicalShiftRightExpression": (">>", ">>>"),
        "BinaryXorExpression": ("^", "~^"),
        "BinaryXnorExpression": ("~^", "^"),
    },
}

# The last three classes above are typing slips: an operator written as the one
# a character away from it. What sets them apart from the six before them is
# that most of their sites are no defect at all, so each is filtered down to the
# sites where the slip can be seen.
#
# A logical operator and its bitwise twin agree whenever both operands are a
# single bit, which in RTL that lints clean is nearly always. On single bits
# the slip only shows through precedence - & binds tighter than |, and both
# tighter than && and || - so
#
#     p || q && r    ->    p | q && r        is (p | q) && r, and differs
#     p || q && r    ->    p || q & r        is p || (q & r), and does not
#
# and only the first is offered. Whether the operands regroup is not worked out
# from a precedence table; the mutated expression is parsed again and its
# operands compared with the ones it had.
#
# On vectors the two always differ: a && b asks whether both are non-zero, and
# a & b whether they have a bit in common. Written the logical way round the
# slip is a plain splice. Written the bitwise way round it is not, because the
# result drops from a vector to a single bit and every expression it takes part
# in is suddenly the wrong width - a mutant that fails to build and is scored as
# detected without a testbench having noticed anything. So the value is what the
# slip would compute and the width is what the golden expression had,
#
#     a & b    ->    $bits(a & b)'(|(a) && |(b))
#     ~a       ->    $bits(a)'(!(|(a)))
#
# which is the zero extension the language would have applied anyway, spelled
# out, with each operand reduced to the truth value && would have taken of it.
LOGICAL_BITWISE = "logical_bitwise"
BITWISE_LOGICAL = "bitwise_logical"
TYPO = "typo"
TYPO_CLASSES = (LOGICAL_BITWISE, BITWISE_LOGICAL, TYPO)

BITWISE_LOGICAL_BINARY = "$bits({left} {old} {right})'({any_left} {new} {any_right})"
BITWISE_LOGICAL_UNARY = "$bits({operand})'(!({any_operand}))"

# Types whose width is whatever their packed dimensions say, one bit with none.
# Anything else - an int, a struct, a typedef - is a width this file alone does
# not give, and a signal of such a type is never taken to be a single bit.
SCALAR_TYPES = {"LogicType", "BitType", "RegType", "ImplicitType"}

# Expressions that are a single bit whatever they are built from.
SINGLE_BIT_KINDS = {
    "EqualityExpression",
    "InequalityExpression",
    "CaseEqualityExpression",
    "CaseInequalityExpression",
    "WildcardEqualityExpression",
    "WildcardInequalityExpression",
    "LessThanExpression",
    "LessThanEqualExpression",
    "GreaterThanExpression",
    "GreaterThanEqualExpression",
    "LogicalAndExpression",
    "LogicalOrExpression",
    "LogicalImplicationExpression",
    "LogicalEquivalenceExpression",
    "UnaryLogicalNotExpression",
    "UnaryBitwiseAndExpression",
    "UnaryBitwiseOrExpression",
    "UnaryBitwiseXorExpression",
    "UnaryBitwiseNandExpression",
    "UnaryBitwiseNorExpression",
    "UnaryBitwiseXnorExpression",
    "InsideExpression",
}

# Expressions as wide as their operands, so a single bit when those all are.
SAME_WIDTH_KINDS = {
    "BinaryAndExpression",
    "BinaryOrExpression",
    "BinaryXorExpression",
    "BinaryXnorExpression",
    "UnaryBitwiseNotExpression",
}

# Where an expression is only ever asked whether it is zero. a | b is non-zero
# exactly when a || b is true, so in these places that pair cannot be told apart
# whatever the widths. A comparison against zero asks the same question, and is
# recognised by the literal on its other side.
TRUTH_CONTEXTS = {
    "ConditionalPattern",
    "LogicalAndExpression",
    "LogicalOrExpression",
    "UnaryLogicalNotExpression",
    "UnaryBitwiseOrExpression",
    "UnaryBitwiseNorExpression",
}
TRUTH_COMPARISONS = {"EqualityExpression", "InequalityExpression"}

# Operators whose operands are sized and signed together, so that one unsigned
# operand makes all of them unsigned. This is what decides whether >>> shifts a
# sign in: s >>> 1 is an arithmetic shift standing alone and a logical one in
# (s >>> 1) ^ u, where the unsigned u has made s unsigned first.
SIGN_SHARING = {
    "AddExpression",
    "SubtractExpression",
    "MultiplyExpression",
    "DivideExpression",
    "ModExpression",
    "BinaryAndExpression",
    "BinaryOrExpression",
    "BinaryXorExpression",
    "BinaryXnorExpression",
}
SIGN_COMPARING = {
    "EqualityExpression",
    "InequalityExpression",
    "LessThanExpression",
    "LessThanEqualExpression",
    "GreaterThanExpression",
    "GreaterThanEqualExpression",
}
SIGN_KEEPING = {"UnaryMinusExpression", "UnaryPlusExpression", "UnaryBitwiseNotExpression"}
RIGHT_SHIFTS = {"ArithmeticShiftRightExpression", "LogicalShiftRightExpression"}
SHIFTS = RIGHT_SHIFTS | {"ArithmeticShiftLeftExpression", "LogicalShiftLeftExpression"}
ZERO_LITERAL = re.compile(r"(\d+\s*)?'\s*[sS]?[bBoOdDhH]\s*[0_]+|'0|0+")

# Pipeline defects are structural rather than a swapped operator: a registered
# assignment gains an extra stage, so the signal arrives one cycle late. The
# statement is rewritten through a new register,
#
#     y <= result;    ->    begin avl_pipe_1 <= result; y <= avl_pipe_1; end
#
# with a register declared alongside. Sized with $bits so the width does not have
# to be inferred, and initialised so that the extra stage does not push an X
# through the design out of reset.
PIPELINE = "pipeline"
PIPELINE_KIND = "NonblockingAssignmentExpression"

PIPELINE_BLOCKS = {"AlwaysBlock", "AlwaysFFBlock"}

# A constant assignment is the reset arm of a register, near enough. Delaying a
# constant models nothing anybody would call a pipeline bug.
PIPELINE_SKIP_RHS = {
    "IntegerLiteralExpression",
    "IntegerVectorExpression",
    "UnbasedUnsizedLiteralExpression",
    "StringLiteralExpression",
}

# The register is declared immediately above the always block it feeds, which is
# below every declaration that block could refer to. Declaring it at the top of
# the module instead would put $bits(target) ahead of the target's own
# declaration, and yosys - unlike Verilator - will not resolve that.
PIPELINE_DECL = (
    "logic [$bits({target})-1:0] {reg} = '0;\n"
    "\n{indent}"
)
PIPELINE_STMT = "begin {reg} <= {rhs}; {target} <= {reg}; end"

# Sign defects negate the value assigned to a signed variable,
#
#     y = a + 1;    ->    y = -(a + 1);
#
# which models a sign that was dropped or applied the wrong way round. Only
# signed variables are eligible: negating an unsigned one is not a sign error,
# it is a wrap, and the design would never have been written that way.
SIGN = "sign"
SIGN_KINDS = {"AssignmentExpression", "NonblockingAssignmentExpression"}
SIGN_STMT = "-({rhs})"

# Types that are signed unless declared otherwise. Everything else - logic, bit,
# reg - is unsigned unless it says "signed".
SIGNED_BY_DEFAULT = {
    "IntType",
    "IntegerType",
    "ByteType",
    "ShortIntType",
    "LongIntType",
}

# Negating '0 gives '0, and negating '1 is a curiosity rather than a defect.
# Every other constant is worth flipping.
SIGN_SKIP_RHS = {"UnbasedUnsizedLiteralExpression"}

# Array defects reverse a declared dimension,
#
#     logic [W-1:0] a;      ->    logic [0:W-1] a;      packed
#     logic a [0:N-1];      ->    logic a [N-1:0];      unpacked
#
# which models a range written the wrong way round. Packed and unpacked are
# separate classes because they break different things: reversing a packed
# dimension renumbers the bits, so it shows up through bit selects, while
# reversing an unpacked one reorders the elements, so it shows up through
# assignment patterns and iteration order.
ARRAY_PACKED = "array_packed"
ARRAY_UNPACKED = "array_unpacked"
ARRAY_KIND = "VariableDimension"

# Width defects take a bit off a packed declaration, modelling a bus declared
# one bit too narrow so that its top bit is quietly lost,
#
#     logic [7:0] x;   ->   logic [6:0] x;
#
# Narrowing on its own does not compile cleanly: every expression the signal
# takes part in is suddenly a bit short, and Verilator turns those width
# warnings into errors, so the mutant would fail to build and be scored as
# detected without a testbench having noticed anything. Each reference is
# therefore cast back to the original width, and each assignment to it cast down
# to the new one, which leaves the widths as they were everywhere except inside
# the signal itself - which is precisely the defect.
WIDTH = "width"
WIDTH_KIND = "VariableDimension"
WIDTH_READ = "{width}'({read})"
WIDTH_WRITE = "{width}'({rhs})"

# Condition defects hold a branch permanently open or permanently shut,
#
#     if (en) ...   ->   if (1'b1) ...   and   if (1'b0) ...
#
# which asks whether the tests exercise both arms and whether anything notices
# when one of them stops happening. Line coverage says the branch ran; this says
# whether its consequence is checked.
CONDITION = "condition"
CONDITION_KINDS = {"ConditionalStatement", "ConditionalExpression"}
CONDITION_VALUES = ("1'b1", "1'b0")
CONDITION_ALREADY = {"1'b1", "1'b0", "1", "0", "'1", "'0", "1'd1", "1'd0"}

# Statement defects drop a registered assignment, so the register holds instead
# of updating. The reset arm is left alone - dropping that is a register that is
# never reset, which is a different defect and usually an invisible one. Where pipeline says "late", this says "never": a dropped write, a
# missing enable, an update path nobody wired up. The statement is replaced by a
# null statement rather than removed, so that an if with no begin/end around it
# is still an if with a statement after it.
STATEMENT = "statement"
STATEMENT_KIND = "NonblockingAssignmentExpression"
STATEMENT_NULL = ";"

# Operand defects turn a non-commutative operator around,
#
#     a - b   ->   b - a
#
# keeping the operator and reversing the meaning, which is a bug the operator
# swaps cannot reach. Commutative operators are excluded: swapping the operands
# of an add or an and produces a mutant that cannot differ from the original.
OPERAND = "operand"
OPERAND_KINDS = {
    "SubtractExpression",
    "DivideExpression",
    "ModExpression",
    "LessThanExpression",
    "LessThanEqualExpression",
    "GreaterThanExpression",
    "GreaterThanEqualExpression",
    "LogicalShiftLeftExpression",
    "LogicalShiftRightExpression",
}

# Assignment defects swap the two kinds of assignment in a clocked block,
#
#     x <= a;   ->   x = a;      blocking
#     x = a;    ->   x <= a;     nonblocking
#
# which is the classic race: a blocking assignment in sequential logic hands the
# new value to whatever reads it next, a nonblocking one hands over the old one.
# Both are only offered where the target is read again later in the same block,
# because that is the only place the difference can be seen - and only in an
# edge triggered block, since a nonblocking assignment in combinational logic is
# a COMBDLY error rather than a defect.
BLOCKING = "blocking"
NONBLOCKING = "nonblocking"
BLOCKING_KIND = "NonblockingAssignmentExpression"
NONBLOCKING_KIND = "AssignmentExpression"

# The typing slips come last, so that asking for a handful of mutations of every
# class still reaches the classes that were here before them.
# Constant defects get a literal wrong by the least it can be wrong,
#
#     '0       ->   '1          1'b0   ->   1'b1
#     8'd3     ->   8'd4        cnt + 1   ->   cnt + 0
#
# which is a reset value, a threshold, an increment or a tie-off that is not
# what the specification said. A sized literal goes up by one, or down where
# going up would not fit; an unsized one goes down by one, or from zero to one,
# so the mutant is never a number its context is too narrow for.
#
# A literal is left alone wherever changing it is a change to the structure
# rather than to a value: a dimension, a range, a parameter, a bit select, a
# replication count, a loop bound, a generate condition, a delay. A case label
# is left to the case class.
CONSTANT = "constant"
CONSTANT_KINDS = {
    "IntegerLiteralExpression",
    "IntegerVectorExpression",
    "UnbasedUnsizedLiteralExpression",
}
CONSTANT_BASED = re.compile(r"(\d[\d_]*)?(\s*'\s*[sS]?([bBoOdDhH])\s*)([0-9a-fA-F_]+)")
CONSTANT_RADIX = {"b": 2, "o": 8, "d": 10, "h": 16}
CONSTANT_FORMAT = {"b": "b", "o": "o", "d": "d", "h": "x"}

# Constructs whose header is structure and whose body is logic, with the part
# that is the body. A literal under one of these is only a site inside it.
CONSTANT_BODIES = {
    "ForLoopStatement": ("statement",),
    "LoopGenerate": ("block",),
    "IfGenerate": ("block", "elseClause"),
    "StandardCaseItem": ("clause",),
}
CONSTANT_SKIP_PARENTS = {"BitSelect", "DelayControl", "Delay3"}

# Case defects work on the items of a case statement,
#
#     2'd0: y = a;          2'd0: y = b;
#     2'd1: y = b;    ->    2'd1: y = a;        two neighbours swapped
#
#     2'd1: y = b;    ->                        dropped, so that 2'd1 takes
#     default: y = '0;      default: y = '0;    the default
#
# which is a decoder or a state machine with two entries crossed, or with one
# missing. The condition class only reaches if and ?:, so without this a design
# whose control is all case statements has nothing mutated in it. An item is
# only dropped where there is a default to catch it: without one the mutant is
# a latch or an unassigned variable, not a wrong decode.
#
# A wildcard label is narrowed, one wildcard digit at a time,
#
#     4'b1??0: y = b;    ->    4'b10?0: y = b;
#
# which is a decode that matches less than it should: the encodings left out
# take a later item or the default. Only casez, casex and case inside have
# wildcards, and only a case with a default is narrowed. The digit becomes 0,
# or 1 where 0 would change nothing or would leave the item nothing of its own
# to match - an earlier item already taking those encodings - which a
# simulator may refuse to build. Widening is not offered: it can make two items
# overlap, which under unique is an error rather than a wrong decode.
CASE = "case"
CASE_KIND = "CaseStatement"
CASE_SWAP = "CaseSwap"
CASE_DROP = "CaseDrop"
CASE_NARROW = "CaseNarrow"
CASE_LABEL = re.compile(r"(\d[\d_]*)\s*'\s*[sS]?([bBoOdDhH])\s*([0-9a-fA-FxXzZ?_]+)")
CASE_DIGIT_BITS = {"b": 1, "o": 3, "h": 4}
# Above this many wildcard bits the encodings of a label are not enumerated,
# and the narrowing is offered unchecked.
CASE_ENUMERATE = 12

# Concatenation defects swap two neighbouring elements,
#
#     {hi, lo}   ->   {lo, hi}
#
# which is a field, a byte or a padding bit on the wrong side. The width of the
# whole is unchanged, so the mutant builds whatever the widths of the two.
CONCAT = "concat"
CONCAT_KIND = "ConcatenationExpression"

# Signal defects read the wrong signal,
#
#     y <= a_data;   ->   y <= b_data;
#
# which is the copy and paste bug: a block duplicated for a second channel with
# one name left unchanged. Every reference could be swapped for every other
# signal, which is far more mutants than anybody wants, so each reference gets
# exactly one substitute: the signal of the same declared type and dimensions
# that is declared nearest to it, the earlier of two equally near.
#
# The substitute has to leave a design that still builds and is still a design.
# Outside a clocked block it is therefore only ever an input port or a register,
# never something driven combinationally - reading one of those where it was not
# read before can close a combinational loop, which a simulator refuses. Clocks
# and resets are neither swapped nor swapped in, a signal is not swapped for the
# target of the assignment it is read in, and a reference that is driven rather
# than read - an assignment target, a port connection - is not a site.
SIGNAL = "signal"
SIGNAL_KINDS = {"IdentifierName", "IdentifierSelectName"}

# What --list-types says about each of them, beyond the operators.
TYPO_NOTES = {
    LOGICAL_BITWISE: (
        "A logical operator is written as its bitwise twin. The two agree",
        "on single bits, so a site is only offered where they cannot: on",
        "a vector, or where the swap hands an operand to a neighbouring",
        "operator, since & and | bind tighter than && and ||.",
    ),
    BITWISE_LOGICAL: (
        "The same slip the other way. On a vector the result is cast",
        "back to the width the expression had, so that the mutant still",
        "compiles without width warnings: a & b becomes",
        "$bits(a & b)'(|(a) && |(b)).",
    ),
    TYPO: (
        "The other operators one character from a neighbour. A right",
        "shift is only offered where its left operand is signed, the one",
        "place >>> and >> differ. <<< and << never do, == and === differ",
        "only on X and Z, and * for ** can change the width of the result,",
        "so none of those is offered.",
    ),
}

ALL_TYPES = [
    *(group for group in MUTATIONS if group not in TYPO_CLASSES),
    PIPELINE,
    SIGN,
    ARRAY_PACKED,
    ARRAY_UNPACKED,
    WIDTH,
    CONDITION,
    STATEMENT,
    OPERAND,
    BLOCKING,
    NONBLOCKING,
    *TYPO_CLASSES,
    CONSTANT,
    CASE,
    CONCAT,
    SIGNAL,
]

# Every line a mutation changes is marked, so that a mutant turning up in an
# editor, a debugger or a waveform cannot be mistaken for the golden source.
MUTATION_MARK = "AVL MUTATION"
MUTATION_COMMENT = "/* " + MUTATION_MARK + " - {why} */"

# Dropped into every directory the tool creates. The output directory is emptied
# on each run, and --output is a path like any other, so the marker is how the
# next run tells a directory of its own mutants from one that holds a design.
OUTPUT_MARKER = ".avl-mutants"
OUTPUT_MARKER_TEXT = (
    "Written by avl-mutation-testing. Everything in this directory is deleted\n"
    "and regenerated on the next run. Remove this file to protect it.\n"
)

# Syntax contexts that look like mutable expressions but are elaboration time
# constants. Mutating a port width, a part select range or a parameter is a
# structural change or a compile error, not a design bug, so anything under
# these is skipped. A bit select with a variable index is deliberately absent:
# mem[wptr + 1] is real logic and worth mutating.
SKIP_CONTEXTS = {
    "VariableDimension",
    "RangeDimensionSpecifier",
    "SimpleRangeSelect",
    "AscendingRangeSelect",
    "DescendingRangeSelect",
    "CastExpression",
    "SignedCastExpression",
    "ParameterDeclaration",
    "TypeParameterDeclaration",
    "ParameterPortList",
    "ParameterValueAssignment",
    "TypeReference",
    "EnumType",
}

# Syntax contexts a reference cannot be wrapped in a cast, because what looks
# like a read of the signal is really a place the signal is driven from. The
# width class narrows a declaration and casts every reference back, so a signal
# reached through one of these is left alone entirely.
UNCASTABLE_CONTEXTS = {
    "NamedPortConnection",
    "OrderedPortConnection",
}


def _pyslang():
    """
    Import pyslang. It is a hard dependency, imported here rather than at module
    scope to keep its native extension out of processes that never mutate.

    :return: The pyslang.syntax module.
    :rtype: module
    """
    try:
        import pyslang.syntax as syntax
    except ImportError:
        sys.exit(
            "avl-mutation-testing requires pyslang, which should have been installed with AVL.\n"
            "  pip install --upgrade avl-core"
        )
    return syntax


def _kind(node) -> str:
    """
    Return the bare SyntaxKind name of a node, e.g. "AddExpression".

    The visitor passes both syntax nodes and tokens, and tokens carry a
    TokenKind, so the prefix is what distinguishes them.

    :param node: A pyslang syntax node or token.
    :return: The kind name, or an empty string for anything else.
    :rtype: str
    """
    kind = str(getattr(node, "kind", ""))
    return kind.split(".")[-1] if kind.startswith("SyntaxKind.") else ""


def _ancestors(node):
    """
    Yield the kind name of every ancestor of a node, innermost first.

    :param node: A pyslang syntax node.
    :return: Generator of ancestor kind names.
    """
    parent = node.parent
    while parent is not None:
        yield _kind(parent)
        parent = parent.parent


def _enclosing_module(node) -> str | None:
    """
    Return the name of the module a node sits in.

    :param node: A pyslang syntax node.
    :return: The module name, or None if the node is outside a module.
    :rtype: str | None
    """
    module = _module_of(node)
    return module.header.name.valueText if module is not None else None


def _module_of(node):
    """
    Return the ModuleDeclaration a node sits in.

    :param node: A pyslang syntax node.
    :return: The enclosing module declaration, or None.
    """
    parent = node.parent
    while parent is not None:
        if _kind(parent) == "ModuleDeclaration":
            return parent
        parent = parent.parent
    return None


def _is_signed(data_type) -> bool:
    """
    Return whether a declared type is signed.

    :param data_type: The type syntax node of a declaration or port header.
    :return: True if values of the type are signed.
    :rtype: bool
    """
    if data_type is None:
        return False

    signing = getattr(getattr(data_type, "signing", None), "valueText", "")
    if signing:
        return signing == "signed"

    return _kind(data_type) in SIGNED_BY_DEFAULT


def _port_type(node, previous):
    """
    Return the type an ANSI port is declared with.

    A port that gives neither a direction nor a type takes both from the port
    before it: in ``input logic [7:0] a, b`` the second is eight bits as well.

    :param node: An ImplicitAnsiPort syntax node.
    :param previous: The type of the port before it in the list, or None.
    :return: The type syntax node, the previous port's where it is inherited.
    """
    header = node.header
    span = header.sourceRange
    if span.start.offset == span.end.offset and previous is not None:
        return previous
    return getattr(header, "dataType", None)


def signed_variables(tree) -> dict[str, set[str]]:
    """
    Collect the signed variables of every module in a file, by module.

    This reads the declarations rather than elaborating the design, so it sees
    what is written in the file and nothing more. A variable whose signedness
    comes from a typedef or a parameterised type is not recognised, and is
    simply not offered as a site.

    :param tree: A parsed syntax tree.
    :return: Signed variable names, keyed by the module they are declared in.
    :rtype: dict[str, set[str]]
    """
    signed: dict[str, set[str]] = {}
    port = [None]

    def visit(node):
        kind = _kind(node)

        if kind == "DataDeclaration":
            if not _is_signed(node.type):
                return
            # The list is the declarators and the commas between them.
            names = [d.name.valueText for d in node.declarators if _kind(d) == "Declarator"]
        elif kind == "ImplicitAnsiPort":
            port[0] = _port_type(node, port[0])
            if not _is_signed(port[0]):
                return
            names = [node.declarator.name.valueText]
        else:
            return

        module = _enclosing_module(node)
        if module is not None:
            signed.setdefault(module, set()).update(names)

    tree.root.visit(visit)
    return signed


def declarations(tree, src: str = "") -> dict[tuple[str, str], dict | None]:
    """
    Collect the shape of every signal declared in a file, by module and name.

    Like :func:`signed_variables` this reads what is written rather than
    elaborating the design. It is what lets the typing slip classes tell a
    single bit from a vector, and a signed variable from an unsigned one.

    :param tree: A parsed syntax tree.
    :param src: The source text the tree came from. Needed only for ``like``.
    :type src: str
    :return: Per module and name, the number of packed and unpacked dimensions
             and whether the signal is signed. ``packed`` is None where the type
             does not give a width. ``like`` is the same for two signals exactly
             when they are declared with the same type and dimensions,
             ``direction`` is that of a port, and ``order`` counts declarations
             from the top of the file. ``scope`` is the node the declaration
             belongs to - the module, a generate block, a begin-end block, a
             function - and ``offset`` is where the name is declared, which
             together say where the name can be seen from. The whole entry is
             None where one name
             is declared more than once with different shapes.
    :rtype: dict[tuple[str, str], dict | None]
    """
    found: dict[tuple[str, str], dict | None] = {}
    port = [None, None]

    def written(nodes) -> str:
        return " ".join(
            "".join(src[n.sourceRange.start.offset : n.sourceRange.end.offset].split())
            for n in nodes
        )

    def visit(node):
        kind = _kind(node)
        direction = None

        if kind in ("DataDeclaration", "NetDeclaration"):
            data_type = node.type
            declarators = [d for d in node.declarators if _kind(d) == "Declarator"]
        elif kind == "ImplicitAnsiPort":
            # A port that names no type takes its direction from the port
            # before it as well.
            inherited = _port_type(node, port[0]) is port[0] and port[0] is not None
            data_type = port[0] = _port_type(node, port[0])
            if not inherited or port[1] is None:
                port[1] = getattr(getattr(node.header, "direction", None), "valueText", "")
            direction = port[1] or None
            declarators = [node.declarator]
        else:
            return

        # logic, bit, reg and a bare range are one family: a wire [7:0] and a
        # logic [7:0] can stand in for each other. Anything else is only like
        # another signal declared with the very same type.
        packed = None
        if _kind(data_type) in SCALAR_TYPES:
            packed = len(data_type.dimensions)
            family = written(data_type.dimensions)
        else:
            family = "type " + written([data_type] if data_type is not None else [])

        module = _enclosing_module(node)
        # A port belongs to the module, not to the header it is written in.
        scope = _module_of(node) if kind == "ImplicitAnsiPort" else node.parent
        for declarator in declarators:
            shape = {
                "scope": scope,
                "offset": declarator.name.range.start.offset,
                "packed": packed,
                "unpacked": len(declarator.dimensions),
                "signed": _is_signed(data_type),
                "like": (family, _is_signed(data_type), written(declarator.dimensions)),
                "direction": direction,
                "order": len(found),
            }
            key = (module, declarator.name.valueText)

            # A name declared twice is a local shadowing a signal, and which of
            # the two a reference means is a question of scope.
            if key in found:
                same = found[key] is not None and all(
                    found[key][field] == shape[field] for field in ("packed", "unpacked", "like")
                )
                found[key] = found[key] if same else None
            else:
                found[key] = shape

    tree.root.visit(visit)
    return found


def case_pattern(text: str, wild: str) -> tuple[int, int, int] | None:
    """
    Read a case label as the encodings it matches.

    :param text: The label, a sized based literal such as ``4'b1??0``.
    :type text: str
    :param wild: The digits that match anything in this kind of case.
    :type wild: str
    :return: (width, mask, value), a selector s matching where
             ``s & mask == value``, or None if the label is not a literal that
             can be read this way.
    :rtype: tuple[int, int, int] | None
    """
    match = CASE_LABEL.fullmatch(text)
    if match is None:
        return None
    width, radix, digits = int(match[1].replace("_", "")), match[2].lower(), match[3].replace("_", "")
    if width == 0:
        return None

    if radix == "d":
        if not digits.isdigit():
            return None
        return width, (1 << width) - 1, int(digits) & ((1 << width) - 1)

    per = CASE_DIGIT_BITS[radix]
    bits = ""
    for digit in digits:
        if digit in wild:
            bits += "?" * per
        elif digit in "xXzZ?":
            # An x or z that is not a wildcard here never matches anything.
            return None
        else:
            try:
                bits += format(int(digit, 1 << per), f"0{per}b")
            except ValueError:
                return None
    # A short literal is extended with zeros, or with its leading wildcard.
    bits = bits[-width:].rjust(width, "?" if bits[0] == "?" else "0")

    mask = int("".join("0" if b == "?" else "1" for b in bits), 2)
    value = int("".join("0" if b == "?" else b for b in bits), 2)
    return width, mask, value


def case_narrows(before, after, rivals) -> bool:
    """
    Whether narrowing a case label from one pattern to another changes the
    decode and leaves the item something of its own to match.

    :param before: The label as written, from :func:`case_pattern`.
    :param after: The narrowed label, from :func:`case_pattern`.
    :param rivals: The patterns that take an encoding ahead of this label, or
                   to the same body.
    :return: True if some encoding the label loses was this label's own, and
             so is some encoding it keeps. True also where the label has too
             many wildcard bits to enumerate.
    :rtype: bool
    """
    if after is None or after == before:
        return False
    width, mask, value = before
    free = [bit for bit in range(width) if not mask >> bit & 1]
    if len(free) > CASE_ENUMERATE:
        return True

    rivals = [(m, v) for w, m, v in rivals if w == width]
    lost = kept = False
    for pick in range(1 << len(free)):
        encoding = value
        for n, bit in enumerate(free):
            encoding |= (pick >> n & 1) << bit
        if any(encoding & m == v for m, v in rivals):
            continue
        if encoding & after[1] == after[2]:
            kept = True
        else:
            lost = True
        if lost and kept:
            return True
    return False


def bump_literal(text: str) -> str | None:
    """
    Return an integer literal changed by the least it can be.

    :param text: The literal as written, such as ``8'd3``, ``'0`` or ``1``.
    :type text: str
    :return: The changed literal, or None if it holds an X or a Z or is not an
             integer literal at all.
    :rtype: str | None
    """
    text = text.strip()

    if text in ("'0", "'1"):
        return "'1" if text == "'0" else "'0"

    # An unsized number takes the width of what it is used with, so it only
    # ever moves to a value that fits wherever the original did.
    if re.fullmatch(r"\d[\d_]*", text):
        value = int(text.replace("_", ""))
        return str(value - 1 if value else 1)

    match = CONSTANT_BASED.fullmatch(text)
    if match is None:
        return None

    size, base, radix, digits = match.groups()
    digits = digits.replace("_", "")
    try:
        value = int(digits, CONSTANT_RADIX[radix.lower()])
    except ValueError:
        return None

    width = int(size.replace("_", "")) if size else 32
    value = value + 1 if value + 1 < 2**width else value - 1
    if value < 0:
        return None

    changed = format(value, CONSTANT_FORMAT[radix.lower()])
    if radix.lower() != "d":
        changed = changed.zfill(len(digits))
    if digits.isupper():
        changed = changed.upper()
    return f"{size or ''}{base}{changed}"


def _unwrap(node):
    """
    Return the expression inside any parentheses around a node.

    :param node: A pyslang syntax node.
    :return: The innermost expression that is not a parenthesised one.
    """
    while _kind(node) == "ParenthesizedExpression":
        node = node.expression
    return node


def single_bit(node, src: str, declared: dict) -> bool:
    """
    Return whether an expression can be shown to be one bit wide.

    False means not shown, rather than shown to be wider: a struct member, a
    function call or a parameter is simply not known from this file.

    :param node: The expression.
    :param src: The source text the expression came from.
    :type src: str
    :param declared: The declared signals, from :func:`declarations`.
    :type declared: dict
    :return: True if the expression is certainly a single bit.
    :rtype: bool
    """
    node = _unwrap(node)
    kind = _kind(node)

    if kind in SINGLE_BIT_KINDS:
        return True

    if kind in SAME_WIDTH_KINDS:
        operands = [node.operand] if hasattr(node, "operand") else [node.left, node.right]
        return all(single_bit(o, src, declared) for o in operands)

    if kind == "ConditionalExpression":
        return single_bit(node.left, src, declared) and single_bit(node.right, src, declared)

    span = node.sourceRange
    text = src[span.start.offset : span.end.offset].strip()

    if kind == "IntegerVectorExpression":
        return re.match(r"1\s*'", text) is not None

    if kind == "IdentifierName":
        shape = declared.get((_enclosing_module(node), text))
        return shape is not None and shape["packed"] == 0 and shape["unpacked"] == 0

    if kind == "IdentifierSelectName":
        shape = declared.get((_enclosing_module(node), text.split("[")[0].strip()))
        if shape is None or shape["packed"] is None:
            return False

        # Each index takes one dimension off, so indexing every dimension the
        # declaration has leaves one bit. A range select leaves however many
        # bits its bounds say, which is not worked out here.
        selects = [s for s in node.selectors if _kind(s) == "ElementSelect"]
        if any(_kind(getattr(s, "selector", None)) != "BitSelect" for s in selects):
            return False
        return len(selects) == len(node.selectors) == shape["packed"] + shape["unpacked"]

    return False


def signed_expression(node, src: str, declared: dict) -> bool:
    """
    Return whether an expression can be shown to be signed.

    :param node: The expression.
    :param src: The source text the expression came from.
    :type src: str
    :param declared: The declared signals, from :func:`declarations`.
    :type declared: dict
    :return: True if the expression is certainly signed.
    :rtype: bool
    """
    node = _unwrap(node)
    kind = _kind(node)
    span = node.sourceRange
    text = src[span.start.offset : span.end.offset].strip()

    if kind == "IdentifierName":
        shape = declared.get((_enclosing_module(node), text))
        return shape is not None and shape["signed"]

    # A plain decimal number is signed; a based one only if it says so.
    if kind == "IntegerLiteralExpression":
        return True
    if kind == "IntegerVectorExpression":
        return re.search(r"'\s*[sS]", text) is not None
    if kind == "InvocationExpression":
        return text.startswith("$signed")

    if kind in SIGN_SHARING:
        return signed_expression(node.left, src, declared) and signed_expression(
            node.right, src, declared
        )
    if kind == "ConditionalExpression":
        return signed_expression(node.left, src, declared) and signed_expression(
            node.right, src, declared
        )
    if kind in SHIFTS:
        return signed_expression(node.left, src, declared)
    if kind in SIGN_KEEPING:
        return signed_expression(node.operand, src, declared)

    return False


def _keeps_sign(node, src: str, declared: dict) -> bool:
    """
    Return whether an expression is left signed by the expression around it.

    Climbs through every operator that sizes and signs its operands together,
    and gives up at the first one with an operand that is not signed.

    :param node: The expression.
    :param src: The source text the expression came from.
    :type src: str
    :param declared: The declared signals, from :func:`declarations`.
    :type declared: dict
    :return: False if something around the expression is known to make it unsigned.
    :rtype: bool
    """
    child, parent = node, node.parent
    while parent is not None:
        kind = _kind(parent)

        if kind in SIGN_SHARING | SIGN_COMPARING | {"ConditionalExpression"}:
            other = parent.right if parent.left is child else parent.left
            if not signed_expression(other, src, declared):
                return False
            # A comparison is one bit whatever it compared: nothing above it
            # reaches its operands.
            if kind in SIGN_COMPARING:
                return True
        elif kind in SHIFTS:
            # The amount is on its own; only the value shifted shares.
            if parent.right is child:
                return True
        elif kind not in SIGN_KEEPING | {"ParenthesizedExpression"}:
            return True

        child, parent = parent, parent.parent
    return True


def _truth_context(node, src: str) -> bool:
    """
    Return whether an expression is only ever tested for being non-zero.

    :param node: The expression.
    :param src: The source text the expression came from.
    :type src: str
    :return: True if it is a branch decision, the operand of a logical operator
             or an or-reduction, or one side of a comparison against zero.
    :rtype: bool
    """
    child = node
    parent = node.parent
    while _kind(parent) == "ParenthesizedExpression":
        child, parent = parent, parent.parent

    if _kind(parent) in TRUTH_CONTEXTS:
        return True

    if _kind(parent) in TRUTH_COMPARISONS:
        other = parent.right if parent.left is child else parent.left
        span = _unwrap(other).sourceRange
        return ZERO_LITERAL.fullmatch(src[span.start.offset : span.end.offset].strip()) is not None

    return False


def _regrouped(node, src: str, replacement: str) -> tuple[int, int, int, int] | None:
    """
    Return the operands a binary operator has once it has been swapped.

    The operators a typing slip confuses sit at different precedences, so the
    slip can hand an operand to a neighbouring operator: ``p | q && r`` is
    ``(p | q) && r`` where ``p || q && r`` was ``p || (q && r)``. Rather than
    reason about precedence and associativity, the expression is spliced and
    parsed again, and the operator's operands compared with what they were.

    :param node: The binary expression.
    :param src: The source text the expression came from.
    :type src: str
    :param replacement: The operator to swap in.
    :type replacement: str
    :return: Where the left and right operands start and end in the golden
             source, or None if that could not be established.
    :rtype: tuple[int, int, int, int] | None
    """
    syntax = _pyslang()

    # Precedence cannot reach past the expression the operator is part of, and
    # an assignment parses differently standing alone, so stop short of one.
    top = node
    while _kind(top.parent).endswith("Expression") and _kind(top.parent) not in SIGN_KINDS:
        top = top.parent

    base = top.sourceRange.start.offset
    token = node.operatorToken.range
    at = token.start.offset - base
    text = src[base : top.sourceRange.end.offset]
    spliced = text[:at] + replacement + text[token.end.offset - base :]
    moved = len(replacement) - (token.end.offset - token.start.offset)

    tree = syntax.SyntaxTree.fromText(spliced)
    if any(d.isError() for d in tree.diagnostics):
        return None

    operands = []

    def visit(other):
        operator = getattr(other, "operatorToken", None)
        if operator is None or not _kind(other) or not hasattr(other, "left"):
            return
        if operator.range.start.offset == at:
            operands.append(
                (
                    other.left.sourceRange.start.offset,
                    other.left.sourceRange.end.offset,
                    other.right.sourceRange.start.offset,
                    other.right.sourceRange.end.offset,
                )
            )

    tree.root.visit(visit)
    if len(operands) != 1:
        return None

    # Back to offsets in the golden source: everything after the operator sits
    # where the splice pushed it.
    return tuple(base + (o - moved if o > at else o) for o in operands[0])


def _operands(node) -> tuple[int, int, int, int]:
    """
    Return where the operands of a binary expression start and end.

    :param node: The binary expression.
    :return: The start and end of the left operand, then of the right.
    :rtype: tuple[int, int, int, int]
    """
    left, right = node.left.sourceRange, node.right.sourceRange
    return (left.start.offset, left.end.offset, right.start.offset, right.end.offset)


def _regroups(node, src: str, replacement: str) -> bool:
    """
    Return whether swapping a binary operator changes what its operands are.

    :param node: The binary expression.
    :param src: The source text the expression came from.
    :type src: str
    :param replacement: The operator to swap in.
    :type replacement: str
    :return: True if the operands change, or if that could not be established.
    :rtype: bool
    """
    return _regrouped(node, src, replacement) != _operands(node)


def _one_bit_context(node, src: str, declared: dict) -> bool:
    """
    Return whether an expression is evaluated at a width of one bit.

    An operand is widened to the expression it sits in before its operator is
    applied, so a single bit is not always a single bit: assigned to an eight
    bit ``y``, ``~a`` inverts all eight and ``!a`` only the one. This climbs
    through whatever shares its width with the expression and looks at what is
    found on the other side.

    :param node: The expression.
    :param src: The source text the expression came from.
    :type src: str
    :param declared: The declared signals, from :func:`declarations`.
    :type declared: dict
    :return: True if nothing around the expression can be shown to widen it.
    :rtype: bool
    """
    child, parent = node, node.parent
    while parent is not None:
        kind = _kind(parent)

        # Tested for being non-zero, or an element of a concatenation: the
        # expression is as wide as it is by itself.
        if kind in TRUTH_CONTEXTS or kind == "ConcatenationExpression":
            return True

        if kind in SIGN_KINDS:
            return parent.right is child and single_bit(parent.left, src, declared)

        if kind in SHIFTS:
            if parent.right is child:
                return True
        elif kind in SIGN_SHARING | SIGN_COMPARING | {"ConditionalExpression"}:
            other = parent.right if parent.left is child else parent.left
            if not single_bit(other, src, declared):
                return False
            if kind in SIGN_COMPARING:
                return True
        elif kind not in SIGN_KEEPING | {"ParenthesizedExpression"}:
            return False

        child, parent = parent, parent.parent
    return False


def references(tree, src: str) -> dict[tuple[str, str], dict]:
    """
    Collect every reference to every identifier, by module and name.

    :param tree: A parsed syntax tree.
    :param src: The source text the tree came from.
    :type src: str
    :return: Per module and name, the spans that read it, the right hand sides
             that are assigned to it, whether any reference is selected, and
             whether any reference stands somewhere a cast cannot go.
    :rtype: dict[tuple[str, str], dict]
    """
    found: dict[tuple[str, str], dict] = {}

    def entry(node, name):
        return found.setdefault(
            (_enclosing_module(node), name),
            {"reads": [], "writes": [], "selected": False, "uncastable": False},
        )

    def assigned_to(node) -> bool:
        """Whether a node is the target of an assignment rather than a read."""
        parent = node.parent
        return _kind(parent) in SIGN_KINDS and parent.left is node

    def castable(node) -> bool:
        """
        Whether a reference can be wrapped in a cast where it stands.

        A port connection is the instantiation's half of an lvalue, and an
        output port driven by ``8'(sig)`` is a constant pin rather than a
        signal - Verilator calls it an electrical short and refuses to build.
        A reference buried inside the left hand side of an assignment, one
        element of a concatenation say, is an lvalue for the same reason.
        Neither position admits a cast, and which of a module's ports are
        outputs is not knowable from this file alone, so every port connection
        is treated as out of reach.
        """
        child = node
        parent = node.parent
        while parent is not None:
            if _kind(parent) in UNCASTABLE_CONTEXTS:
                return False
            if _kind(parent) in SIGN_KINDS and parent.left is child:
                return False
            child, parent = parent, parent.parent
        return True

    def visit(node):
        kind = _kind(node)

        if kind not in ("IdentifierName", "IdentifierSelectName"):
            return

        span = node.sourceRange
        text = src[span.start.offset : span.end.offset]

        # A selected reference cannot be cast without rewriting the select, so
        # the whole signal is put out of reach of the width class. It is still
        # a reference, and still tells the assignment classes that the target
        # is read below.
        if kind == "IdentifierSelectName":
            record = entry(node, text.split("[")[0].strip())
            record["selected"] = True
            if not assigned_to(node):
                record["reads"].append((span.start.offset, span.end.offset))
            return

        record = entry(node, text.strip())

        if assigned_to(node):
            rhs = node.parent.right.sourceRange
            record["writes"].append((rhs.start.offset, rhs.end.offset))
            return

        record["reads"].append((span.start.offset, span.end.offset))
        if not castable(node):
            record["uncastable"] = True

    tree.root.visit(visit)
    return found


def find_sites(path: str, types: list[str]) -> tuple[str, list[dict]]:
    """
    Parse a source file and locate every candidate mutation site.

    :param path: Path to the SystemVerilog source file.
    :type path: str
    :param types: Mutation classes to consider, keys of :data:`MUTATIONS`.
    :type types: list[str]
    :return: The source text and the candidate sites, in source order.
    :rtype: tuple[str, list[dict]]
    """
    syntax = _pyslang()

    tree = syntax.SyntaxTree.fromFile(path)

    # Errors only. pyslang reports warnings through the same list, and a
    # redefined macro or a mismatched end label is ordinary in real RTL and no
    # obstacle at all to finding the operators in a file.
    errors = [d for d in tree.diagnostics if d.isError()]
    if errors:
        sys.exit(f"{path}: {len(errors)} parse error(s); cannot mutate")

    src = Path(path).read_text()
    manager = tree.sourceManager
    signed = signed_variables(tree) if SIGN in types else {}

    # The width class needs to know where a signal is referenced so it can cast
    # each one; the assignment classes need to know whether the target is read
    # again below.
    refs = references(tree, src) if {WIDTH, BLOCKING, NONBLOCKING} & set(types) else {}

    # The typing slips need to know a single bit from a vector, and a signed
    # variable from an unsigned one.
    declared = declarations(tree, src) if {*TYPO_CLASSES, SIGNAL} & set(types) else {}

    # One operator can belong to more than one class - && is swapped for || by
    # logical and written as & by logical_bitwise - and those are different
    # defects, so a kind carries every mutation that was asked for.
    wanted: dict[str, list[tuple[str, str]]] = {}
    for group in types:
        for kind, (_, new_op) in MUTATIONS.get(group, {}).items():
            wanted.setdefault(kind, []).append((group, new_op))

    sites: list[dict] = []

    def text_of(node):
        span = node.sourceRange
        return src[span.start.offset : span.end.offset].strip()

    def truth_of(node):
        # The or-reduction of an operand: what a logical operator makes of it.
        text = text_of(node)
        return f"|{text}" if _kind(node) == "ParenthesizedExpression" else f"|({text})"

    def extent(node):
        span = node.sourceRange
        return (span.start.offset, span.end.offset)

    def slip(node, group, new_op):
        """
        Decide what a typing slip does at a site.

        :return: None where the slip cannot change the design, an empty string
                 where the operator alone is rewritten, and otherwise the start
                 and end of what is replaced and the text that replaces it.
        """
        span = node.sourceRange
        whole = (span.start.offset, span.end.offset)
        old_op = node.operatorToken.valueText
        unary = hasattr(node, "operand")

        if group == TYPO:
            if ">>" not in old_op:
                return ""

            # The two right shifts differ only in what they shift in at the
            # top, and only a left operand that is signed - and still signed
            # once the expression around it has had its say - has a sign to
            # shift in.
            if not _keeps_sign(node, src, declared):
                return None
            if signed_expression(node.left, src, declared):
                return ""

            # Nobody writes >>> without meaning it, so that one is offered
            # unless its operand is plainly unsigned. >> is offered only where
            # the operand is plainly signed.
            left = _unwrap(node.left)
            unsigned = (
                _kind(left) == "IdentifierName"
                and declared.get((_enclosing_module(node), text_of(left))) is not None
            )
            return "" if old_op == ">>>" and not unsigned else None

        if unary:
            # On one bit ! and ~ are the same operator - provided it is still
            # one bit when the operator is applied. Anywhere wider, ~ inverts
            # the bits the operand was extended with and ! does not.
            if single_bit(node.operand, src, declared) and _one_bit_context(node, src, declared):
                return None
            if group == LOGICAL_BITWISE:
                return ""
            return (
                *whole,
                BITWISE_LOGICAL_UNARY.format(
                    operand=text_of(node.operand), any_operand=truth_of(node.operand)
                ),
            )

        narrow = single_bit(node.left, src, declared) and single_bit(node.right, src, declared)
        either = "|" in old_op

        if group == LOGICAL_BITWISE:
            # The pair agree on single bits, and | agrees with || wherever the
            # result is only tested for being non-zero, so there the slip shows
            # only if it hands an operand to a neighbouring operator.
            if narrow or (either and _truth_context(node, src)):
                return "" if _regroups(node, src, new_op) else None
            return ""

        operands = _regrouped(node, src, new_op)
        regrouped = operands != _operands(node)
        if narrow:
            return "" if regrouped else None

        # The slip takes its operands as the language would hand them over, not
        # as the golden expression grouped them: a && b | c is a && (b | c).
        # The cast then goes round all of what the operator now covers, which
        # is only possible where that is one expression in the golden source.
        if operands is not None and regrouped:
            wide = (operands[0], operands[3])
            covers = node
            while covers is not None and extent(covers) != wide:
                covers = covers.parent if _kind(covers.parent).endswith("Expression") else None
            if covers is not None:
                left, right = src[operands[0] : operands[1]], src[operands[2] : operands[3]]
                golden = src[wide[0] : wide[1]]
                return (*wide, f"$bits({golden})'(|({left}) {new_op} |({right}))")

        if either and _truth_context(node, src):
            return None
        return (
            *whole,
            BITWISE_LOGICAL_BINARY.format(
                left=text_of(node.left),
                right=text_of(node.right),
                old=old_op,
                new=new_op,
                any_left=truth_of(node.left),
                any_right=truth_of(node.right),
            ),
        )

    def operator_site(node, kind, group, new_op):
        # A comparison that forms a branch decision belongs to the condition
        # class, which would otherwise generate the very same mutant. Only
        # handed over when condition was actually asked for, so that compare on
        # its own still reaches every comparison.
        if (
            CONDITION in types
            and kind in MUTATIONS["compare"]
            and "ConditionalPredicate" in set(_ancestors(node))
        ):
            return None

        span = node.sourceRange
        start, end = span.start.offset, span.end.offset
        token = node.operatorToken.range

        # An operator that came out of a macro is not in this file at the
        # offsets it reports - they index the macro's own text - so a splice
        # there would land on whatever the file happens to hold instead.
        if any(manager.isMacroLoc(at) for at in (span.start, span.end, token.start, token.end)):
            return None

        # Rewrite the operator token by its own span rather than by a string
        # replace, so operands that happen to contain the operator text are
        # never touched.
        original = src[start:end]
        mutated = (
            original[: token.start.offset - start] + new_op + original[token.end.offset - start :]
        )
        edits = [(token.start.offset, token.end.offset, new_op)]

        # A typing slip is only a defect where it can be seen, and written the
        # bitwise way round on a vector it needs more than the operator
        # rewritten to keep the widths around it as they were.
        if group in TYPO_CLASSES:
            rewrite = slip(node, group, new_op)
            if rewrite is None:
                return None
            if rewrite:
                edits = [rewrite]

                # A slip that regrouped covers more than the operator it began
                # at, and is reported as all of what it changed.
                start, end = rewrite[0], rewrite[1]
                original = src[start:end]
                mutated = (
                    original[: token.start.offset - start]
                    + new_op
                    + original[token.end.offset - start :]
                )

        return {
            "type": group,
            "line": _line_of(src, start),
            "start": start,
            "end": end,
            "op_start": token.start.offset,
            "op_end": token.end.offset,
            # As it is written in the source: xnor is spelled both ~^ and ^~.
            "operator": node.operatorToken.valueText,
            "mutated_operator": new_op,
            "original": " ".join(original.split()),
            "mutated": " ".join(mutated.split()),
            "_edits": edits,
        }

    def pipeline_site(node):
        # Only a whole signal can gain a stage. A bit select or an array element
        # would need its index delayed too, which is a different defect.
        if _kind(node.left) != "IdentifierName":
            return None
        if _kind(node.right) in PIPELINE_SKIP_RHS:
            return None

        block = node.parent
        while block is not None and _kind(block) not in PIPELINE_BLOCKS:
            block = block.parent
        if block is None:
            return None

        statement = node.parent
        if _kind(statement) != "ExpressionStatement":
            return None

        if _module_of(node) is None:
            return None

        # Match the always block's own indentation so the declaration lands
        # where a person would have put it.
        block_at = block.sourceRange.start.offset
        line_start = src.rfind("\n", 0, block_at) + 1
        indent = src[line_start:block_at]
        if indent.strip():
            indent = "    "

        span = statement.sourceRange
        start, end = span.start.offset, span.end.offset
        target = src[node.left.sourceRange.start.offset : node.left.sourceRange.end.offset].strip()
        rhs = src[node.right.sourceRange.start.offset : node.right.sourceRange.end.offset].strip()
        original = " ".join(src[start:end].split())

        return {
            "type": PIPELINE,
            "line": manager.getLineNumber(span.start),
            "start": start,
            "end": end,
            "op_start": None,
            "op_end": None,
            "operator": "<=",
            "mutated_operator": "<= delayed one cycle",
            "target": target,
            "original": original,
            "mutated": f"{target} delayed 1 cycle",
            # Filled in once the mutation has been numbered - the register is
            # named after the mutation so that two of them cannot collide.
            "_pipeline": {
                "target": target,
                "rhs": rhs,
                "decl_at": block_at,
                "indent": indent,
            },
        }

    def declared_name(node):
        """Best effort name of what a dimension belongs to, for the report."""
        parent = node.parent
        while parent is not None:
            kind = _kind(parent)
            if kind == "Declarator":
                return parent.name.valueText
            if kind == "ImplicitAnsiPort":
                return parent.declarator.name.valueText
            if kind == "DataDeclaration":
                return parent.declarators[0].name.valueText
            parent = parent.parent
        return "?"

    def clocked_block(node):
        """The enclosing always block, if it is edge triggered."""
        control = node.parent
        while control is not None and _kind(control) != "TimingControlStatement":
            control = control.parent
        if control is None:
            return None
        timing = getattr(control, "timingControl", None)
        if timing is None:
            return None
        edge = timing.sourceRange
        if "edge" not in src[edge.start.offset : edge.end.offset]:
            return None
        return control

    def assignment_site(node, group, replacement):
        if _kind(node.parent) != "ExpressionStatement":
            return None
        if _kind(node.left) != "IdentifierName":
            return None

        block = clocked_block(node)
        if block is None:
            return None

        target = src[node.left.sourceRange.start.offset : node.left.sourceRange.end.offset].strip()

        # Which kind of assignment this is only matters to whoever reads the
        # target next. If nothing after it reads the target, the two are
        # indistinguishable and the mutation is dead on arrival.
        #
        # "After it" means the begin/end it sits in, not the whole always block:
        # a reset arm and the arm beside it are different paths, and a read over
        # in the other one is never reached from here.
        statement = node.parent
        scope = statement
        while scope is not None and _kind(scope) != "SequentialBlockStatement":
            scope = scope.parent
        if scope is None:
            scope = block

        # A read, not merely an occurrence of the name. Searching the source
        # text counts the target in a comment, and counts a later assignment to
        # it - and neither of those can tell the two kinds of assignment apart,
        # so either one invents a mutation that no testbench could ever catch
        # and reports it as a hole in the verification.
        record = refs.get((_enclosing_module(node), target))
        after = statement.sourceRange.end.offset
        until = scope.sourceRange.end.offset
        if record is None or not any(after <= start < until for start, _ in record["reads"]):
            return None

        token = node.operatorToken.range
        span = node.sourceRange
        start, end = span.start.offset, span.end.offset
        original = " ".join(src[start:end].split())
        mutated = original.replace(node.operatorToken.valueText, replacement, 1)

        return {
            "type": group,
            "line": manager.getLineNumber(span.start),
            "start": start,
            "end": end,
            "op_start": token.start.offset,
            "op_end": token.end.offset,
            "operator": node.operatorToken.valueText,
            "mutated_operator": replacement,
            "target": target,
            "original": original,
            "mutated": " ".join(mutated.split()),
            "_edits": [(token.start.offset, token.end.offset, replacement)],
        }

    def condition_sites(node):
        predicate = getattr(node, "predicate", None)
        if predicate is None:
            return []

        span = predicate.sourceRange
        start, end = span.start.offset, span.end.offset
        original = " ".join(src[start:end].split())

        # A condition that is already constant has nothing to hold open.
        if original in CONDITION_ALREADY:
            return []

        # The reset arm of a clocked block is not a branch like the others.
        # Holding it open or shut leaves the reset edge sensitive but unused,
        # which is a malformed design rather than a defect - and one that
        # equivalence checking cannot read.
        control = node.parent
        while control is not None and _kind(control) != "TimingControlStatement":
            control = control.parent
        if control is not None:
            timing = getattr(control, "timingControl", None)
            if timing is not None:
                edge = timing.sourceRange
                edges = set(re.findall(r"\w+", src[edge.start.offset : edge.end.offset]))
                if edges & set(re.findall(r"\w+", original)):
                    return []

        made = []
        for value in CONDITION_VALUES:
            made.append(
                {
                    "type": CONDITION,
                    "line": manager.getLineNumber(span.start),
                    "start": start,
                    "end": end,
                    "op_start": start,
                    "op_end": end,
                    "operator": original,
                    "mutated_operator": value,
                    "original": original,
                    "mutated": value,
                    "_edits": [(start, end, value)],
                }
            )

        # Holding the branch constant asks whether both arms are exercised.
        # Nudging the comparisons the decision is built from asks the sharper
        # question: whether the tests sit on the boundary the branch turns on.
        def compared(inner):
            inner_kind = _kind(inner)
            if inner_kind not in MUTATIONS["compare"]:
                return
            old_op, new_op = MUTATIONS["compare"][inner_kind]
            inner_span = inner.sourceRange
            inner_start, inner_end = inner_span.start.offset, inner_span.end.offset
            token = inner.operatorToken.range
            text = src[inner_start:inner_end]
            swapped = (
                text[: token.start.offset - inner_start]
                + new_op
                + text[token.end.offset - inner_start :]
            )
            made.append(
                {
                    "type": CONDITION,
                    "line": manager.getLineNumber(inner_span.start),
                    "start": inner_start,
                    "end": inner_end,
                    "op_start": token.start.offset,
                    "op_end": token.end.offset,
                    "operator": old_op,
                    "mutated_operator": new_op,
                    "original": " ".join(text.split()),
                    "mutated": " ".join(swapped.split()),
                    "_edits": [(token.start.offset, token.end.offset, new_op)],
                }
            )

        predicate.visit(compared)
        return made

    def statement_site(node):
        statement = node.parent
        if _kind(statement) != "ExpressionStatement":
            return None

        # The reset arm assigns a constant, and dropping that models a register
        # that is never reset rather than one that never updates - a different
        # defect, and usually an invisible one in a two state simulator.
        if _kind(node.right) in PIPELINE_SKIP_RHS:
            return None

        block = node.parent
        while block is not None and _kind(block) not in PIPELINE_BLOCKS:
            block = block.parent
        if block is None:
            return None

        span = statement.sourceRange
        start, end = span.start.offset, span.end.offset
        original = " ".join(src[start:end].split())

        return {
            "type": STATEMENT,
            "line": manager.getLineNumber(span.start),
            "start": start,
            "end": end,
            "op_start": None,
            "op_end": None,
            "operator": "<=",
            "mutated_operator": "dropped",
            "original": original,
            "mutated": "dropped, the register holds",
            "_edits": [(start, end, STATEMENT_NULL)],
        }

    def operand_site(node):
        left_range, right_range = node.left.sourceRange, node.right.sourceRange
        left = src[left_range.start.offset : left_range.end.offset]
        right = src[right_range.start.offset : right_range.end.offset]

        # Identical operands swap to themselves.
        if left.strip() == right.strip():
            return None

        span = node.sourceRange
        start, end = span.start.offset, span.end.offset
        operator = node.operatorToken.valueText
        original = " ".join(src[start:end].split())

        return {
            "type": OPERAND,
            "line": manager.getLineNumber(span.start),
            "start": start,
            "end": end,
            "op_start": start,
            "op_end": end,
            "operator": operator,
            "mutated_operator": f"{operator} reversed",
            "original": original,
            "mutated": " ".join(f"{right.strip()} {operator} {left.strip()}".split()),
            "_edits": [
                (left_range.start.offset, left_range.end.offset, right.strip()),
                (right_range.start.offset, right_range.end.offset, left.strip()),
            ],
        }

    def width_site(node):
        # Ports are the module's contract with whatever instantiates it, and
        # narrowing one moves the mismatch to the instantiation - somewhere this
        # mutation cannot reach. Internal declarations only.
        declaration = node.parent
        while declaration is not None and _kind(declaration) not in ("DataDeclaration", "ImplicitAnsiPort"):
            declaration = declaration.parent
        if _kind(declaration) != "DataDeclaration":
            return None

        # An unpacked dimension hangs off the declarator; this is the packed one.
        if _kind(node.parent) == "Declarator":
            return None

        spec = getattr(node, "specifier", None)
        if _kind(spec) != "RangeDimensionSpecifier":
            return None
        selector = getattr(spec, "selector", None)
        if _kind(selector) != "SimpleRangeSelect":
            return None

        if len(declaration.declarators) != 1:
            return None
        name = declaration.declarators[0].name.valueText

        left_range, right_range = selector.left.sourceRange, selector.right.sourceRange
        left = src[left_range.start.offset : left_range.end.offset].strip()
        right = src[right_range.start.offset : right_range.end.offset].strip()

        # The cast needs a width, so both bounds have to be plain numbers. A
        # parameterised range is left alone rather than cast symbolically.
        if not (left.isdigit() and right.isdigit()):
            return None
        high, low = int(left), int(right)
        width = abs(high - low) + 1
        if width < 2:
            return None

        # Take the bit off whichever end is the most significant.
        narrowed = f"{high - 1}:{low}" if high > low else f"{high}:{low - 1}"

        # Narrowing works by casting every reference back to the original
        # width, so a signal with a reference that cannot carry a cast - a port
        # connection, or an element of a concatenation being assigned to - is
        # not a candidate. Casting one of those produces a mutant that does not
        # build, and a mutant that does not build scores as detected without a
        # testbench having noticed anything.
        record = refs.get((_enclosing_module(node), name))
        if record is None or record["selected"] or record["uncastable"]:
            return None

        # A read inside an assignment to the same signal would need the two
        # casts nested. Counters do this; they are simply skipped.
        for read_start, read_end in record["reads"]:
            if any(w0 <= read_start and read_end <= w1 for w0, w1 in record["writes"]):
                return None

        span = node.sourceRange
        start, end = span.start.offset, span.end.offset

        edits = [(selector.sourceRange.start.offset, selector.sourceRange.end.offset, narrowed)]
        for read_start, read_end in record["reads"]:
            edits.append(
                (read_start, read_end, WIDTH_READ.format(width=width, read=src[read_start:read_end]))
            )
        for write_start, write_end in record["writes"]:
            edits.append(
                (
                    write_start,
                    write_end,
                    WIDTH_WRITE.format(width=width - 1, rhs=src[write_start:write_end]),
                )
            )

        return {
            "type": WIDTH,
            "line": manager.getLineNumber(span.start),
            "start": start,
            "end": end,
            "op_start": selector.sourceRange.start.offset,
            "op_end": selector.sourceRange.end.offset,
            "operator": f"{left}:{right}",
            "mutated_operator": narrowed,
            "target": name,
            "original": f"{name} [{left}:{right}]",
            "mutated": f"{name} [{narrowed}], {width} bits -> {width - 1}",
            "_edits": edits,
        }

    def array_site(node):
        spec = getattr(node, "specifier", None)
        if _kind(spec) != "RangeDimensionSpecifier":
            return None

        # A sized dimension such as [4] carries a BitSelect, and there is no
        # range in it to turn around.
        selector = getattr(spec, "selector", None)
        if _kind(selector) != "SimpleRangeSelect":
            return None

        # A dimension hanging off a declarator is unpacked; one hanging off the
        # type is packed. They break different things, so they are separate
        # classes and only the requested one is offered.
        group = ARRAY_UNPACKED if _kind(node.parent) == "Declarator" else ARRAY_PACKED
        if group not in types:
            return None

        if "ParameterDeclaration" in set(_ancestors(node)):
            return None

        left_range = selector.left.sourceRange
        right_range = selector.right.sourceRange
        left = src[left_range.start.offset : left_range.end.offset].strip()
        right = src[right_range.start.offset : right_range.end.offset].strip()

        # [0:0] reversed is [0:0].
        if left == right:
            return None

        span = node.sourceRange
        start, end = span.start.offset, span.end.offset
        original = " ".join(src[start:end].split())
        name = declared_name(node)

        return {
            "type": group,
            "line": manager.getLineNumber(span.start),
            "start": start,
            "end": end,
            "op_start": selector.sourceRange.start.offset,
            "op_end": selector.sourceRange.end.offset,
            "operator": f"{left}:{right}",
            "mutated_operator": f"{right}:{left}",
            "target": name,
            "original": f"{name} {original}",
            "mutated": f"{name} [{right}:{left}]",
            "_edits": [
                (
                    selector.sourceRange.start.offset,
                    selector.sourceRange.end.offset,
                    f"{right}:{left}",
                )
            ],
        }

    def sign_site(node):
        # Only a whole signed variable. A part select is unsigned in
        # SystemVerilog whatever it was carved out of, so negating one models
        # nothing.
        if _kind(node.left) != "IdentifierName":
            return None
        if _kind(node.right) in SIGN_SKIP_RHS:
            return None

        target = src[node.left.sourceRange.start.offset : node.left.sourceRange.end.offset].strip()
        module = _enclosing_module(node)
        if target not in signed.get(module, ()):
            return None

        span = node.sourceRange
        start, end = span.start.offset, span.end.offset
        right = node.right.sourceRange
        rhs = src[right.start.offset : right.end.offset].strip()
        original = " ".join(src[start:end].split())

        return {
            "type": SIGN,
            "line": manager.getLineNumber(span.start),
            "start": start,
            "end": end,
            # The replacement covers exactly the right hand side, so the report
            # can underline what changed in both the golden and the mutant.
            "op_start": right.start.offset,
            "op_end": right.end.offset,
            "operator": node.operatorToken.valueText,
            "mutated_operator": "negated",
            "target": target,
            "original": original,
            "mutated": f"{target} {node.operatorToken.valueText} -({rhs})",
            "_edits": [(right.start.offset, right.end.offset, SIGN_STMT.format(rhs=rhs))],
        }

    def in_file(*nodes) -> bool:
        # Whether none of these came out of a macro, whose offsets index the
        # macro's own text rather than this file.
        return not any(
            manager.isMacroLoc(at)
            for node in nodes
            for at in (node.sourceRange.start, node.sourceRange.end)
        )

    def squash(node) -> str:
        return " ".join(text_of(node).split())

    def constant_site(node):
        if not in_file(node) or SKIP_CONTEXTS & set(_ancestors(node)):
            return None

        parent = node.parent
        if _kind(parent) in CONSTANT_SKIP_PARENTS:
            return None
        if _kind(parent) == "MultipleConcatenationExpression" and parent.expression is node:
            return None

        # Only inside the body of a loop, a generate or a case item: the
        # header of each is structure.
        child, above = node, node.parent
        while above is not None:
            bodies = CONSTANT_BODIES.get(_kind(above))
            if bodies is not None and not any(getattr(above, b, None) is child for b in bodies):
                return None
            # The arguments of a system task are a format string and a file
            # handle more often than they are a value.
            if _kind(above) == "InvocationExpression" and text_of(above).startswith("$"):
                if not text_of(above).startswith(("$signed", "$unsigned")):
                    return None
            child, above = above, above.parent

        changed = bump_literal(text_of(node))
        if changed is None:
            return None

        span = node.sourceRange
        start, end = span.start.offset, span.end.offset

        # Reported in the expression it is part of: 8'd3 on its own says very
        # little about what was changed.
        shown = parent if _kind(parent).endswith("Expression") and in_file(parent) else node
        around = shown.sourceRange.start.offset
        original = src[around : shown.sourceRange.end.offset]
        mutated = original[: start - around] + changed + original[end - around :]

        return {
            "type": CONSTANT,
            "line": _line_of(src, start),
            "start": start,
            "end": end,
            "op_start": start,
            "op_end": end,
            "operator": text_of(node),
            "mutated_operator": changed,
            "original": " ".join(original.split()),
            "mutated": " ".join(mutated.split()),
            "_edits": [(start, end, changed)],
        }

    def case_sites(node):
        items = [item for item in node.items if _kind(item)]
        standard = [item for item in items if _kind(item) == "StandardCaseItem"]
        default = [item for item in items if _kind(item) == "DefaultCaseItem"]
        if not in_file(node, *items) or len(standard) + len(default) != len(items):
            return []

        selector = squash(node.expr)

        def label(item):
            span = item.sourceRange
            return " ".join(src[span.start.offset : item.colon.range.start.offset].split())

        def site(first, last, flavour, what, original, mutated, edits):
            start, end = first.sourceRange.start.offset, last.sourceRange.end.offset
            return {
                "type": CASE,
                "kind": flavour,
                "line": _line_of(src, start),
                "start": start,
                "end": end,
                "op_start": None,
                "op_end": None,
                "operator": "case",
                "mutated_operator": what,
                "original": f"{node.caseKeyword.valueText} ({selector}) {original}",
                "mutated": mutated,
                "_edits": edits,
            }

        made = []

        # Two neighbours with their bodies exchanged, so each label now does
        # what the other one should.
        for one, two in zip(standard, standard[1:], strict=False):
            if squash(one.clause) == squash(two.clause):
                continue
            a, b = one.clause.sourceRange, two.clause.sourceRange
            made.append(
                site(
                    one,
                    two,
                    CASE_SWAP,
                    "swapped",
                    f"{label(one)} | {label(two)}",
                    f"bodies of {label(one)} and {label(two)} swapped",
                    [
                        (a.start.offset, a.end.offset, text_of(two.clause)),
                        (b.start.offset, b.end.offset, text_of(one.clause)),
                    ],
                )
            )

        # One item taken out, so its label falls through to the default. An
        # item that already does what the default does is not worth removing.
        for item in standard if default else []:
            if squash(item.clause) == squash(default[0].clause):
                continue
            span = item.sourceRange
            made.append(
                site(
                    item,
                    item,
                    CASE_DROP,
                    "dropped",
                    label(item),
                    f"{label(item)} dropped, takes the default",
                    [(span.start.offset, span.end.offset, "")],
                )
            )

        # One wildcard digit of a label pinned, so the item matches less.
        wild = "?zZ"
        if node.caseKeyword.valueText == "casex" or str(node.matchesOrInside).strip() == "inside":
            wild += "xX"
        elif node.caseKeyword.valueText != "casez":
            wild = ""

        labels = [
            (item, expr, case_pattern(text_of(expr).strip(), wild))
            for item in standard
            for expr in item.expressions
            if _kind(expr)
        ]
        for at, (item, expr, pattern) in enumerate(labels if default and wild else []):
            if pattern is None or _kind(expr) != "IntegerVectorExpression":
                continue
            # Whatever would take an encoding of this label ahead of it, or
            # with the same body: the items above, and its own other labels.
            rivals = [
                p
                for i, (other, _, p) in enumerate(labels)
                if p is not None and i != at and (i < at or other is item)
            ]
            text = text_of(expr)
            begin = expr.sourceRange.start.offset
            digits = CASE_LABEL.fullmatch(text.strip()).start(3) + len(text) - len(text.lstrip())
            for index in range(digits, len(text)):
                if text[index] not in wild:
                    continue
                for pin in "01":
                    changed = text[:index] + pin + text[index + 1 :]
                    if case_narrows(pattern, case_pattern(changed.strip(), wild), rivals):
                        break
                else:
                    continue
                entry = site(
                    item,
                    item,
                    CASE_NARROW,
                    "narrowed",
                    label(item),
                    f"{text.strip()} narrowed to {changed.strip()}",
                    [(begin + index, begin + index + 1, pin)],
                )
                entry["op_start"], entry["op_end"] = begin + index, begin + index + 1
                made.append(entry)

        return made

    def concat_sites(node):
        if SKIP_CONTEXTS & set(_ancestors(node)):
            return []

        elements = [e for e in node.expressions if _kind(e)]
        if not in_file(node, *elements):
            return []

        span = node.sourceRange
        start, end = span.start.offset, span.end.offset
        whole = src[start:end]

        made = []
        for one, two in zip(elements, elements[1:], strict=False):
            first, second = squash(one), squash(two)

            # The same thing twice swaps to itself, and so do two zeros
            # whatever their widths.
            if first == second:
                continue
            if ZERO_LITERAL.fullmatch(first) and ZERO_LITERAL.fullmatch(second):
                continue

            a, b = one.sourceRange, two.sourceRange
            mutated = (
                whole[: a.start.offset - start]
                + text_of(two)
                + whole[a.end.offset - start : b.start.offset - start]
                + text_of(one)
                + whole[b.end.offset - start :]
            )
            made.append(
                {
                    "type": CONCAT,
                    "line": _line_of(src, a.start.offset),
                    "start": start,
                    "end": end,
                    "op_start": a.start.offset,
                    "op_end": b.end.offset,
                    "operator": f"{first}, {second}",
                    "mutated_operator": f"{second}, {first}",
                    "original": " ".join(whole.split()),
                    "mutated": " ".join(mutated.split()),
                    "_edits": [
                        (a.start.offset, a.end.offset, text_of(two)),
                        (b.start.offset, b.end.offset, text_of(one)),
                    ],
                }
            )

        return made

    def names_in(node) -> set[str]:
        # Every signal named anywhere inside an expression.
        names = set()

        def collect(inner):
            if _kind(inner) in SIGNAL_KINDS:
                names.add(inner.identifier.valueText)

        if _kind(node) in SIGNAL_KINDS:
            names.add(node.identifier.valueText)
        node.visit(collect)
        return names

    def survey():
        """
        Find the signals a substitute must not be, by module.

        :return: The names driven combinationally, and the names that are a
                 clock or a reset.
        """
        driven: dict[str | None, set[str]] = {}
        edges: dict[str | None, set[str]] = {}

        def look(node):
            kind = _kind(node)
            if not kind:
                return
            module = _enclosing_module(node)

            if kind in SIGN_KINDS:
                # An assignment on a clock edge makes a register. Anywhere
                # else it is logic, or might as well be.
                if clocked_block(node) is None:
                    driven.setdefault(module, set()).update(names_in(node.left))
            elif kind in UNCASTABLE_CONTEXTS:
                # Which of an instance's ports are outputs is not known here.
                driven.setdefault(module, set()).update(names_in(node))
            elif kind == "Declarator" and node.initializer is not None:
                driven.setdefault(module, set()).add(node.name.valueText)
            elif kind == "TimingControlStatement":
                control = getattr(node, "timingControl", None)
                if control is not None:
                    span = control.sourceRange
                    words = re.findall(r"\w+", src[span.start.offset : span.end.offset])
                    edges.setdefault(module, set()).update(words)

        tree.root.visit(look)
        return driven, edges

    driven, edges = survey() if SIGNAL in types else ({}, {})

    def signal_site(node):
        if not in_file(node):
            return None

        # The member of a struct or the name inside a scope, s.a, and the key
        # of an assignment pattern, '{a: x}, name something other than the
        # module's signal of that name.
        above = node.parent
        if _kind(above) == "ScopedName" and above.left is not node:
            return None
        if _kind(above) == "AssignmentPatternItem" and above.key is node:
            return None

        module = _enclosing_module(node)
        name = node.identifier.valueText
        shape = declared.get((module, name))
        if shape is None or name in edges.get(module, ()):
            return None

        # A name can be used from where it is declared to the end of the
        # scope it is declared in, and in the scopes inside that one.
        token = node.identifier.range
        scopes = []
        outer = node.parent
        while outer is not None:
            scopes.append(outer)
            outer = outer.parent

        def visible(like) -> bool:
            return like["offset"] < token.start.offset and any(
                like["scope"] is scope for scope in scopes
            )

        if not visible(shape):
            return None

        # Somewhere the signal is read, and read as a value: not a dimension
        # or a parameter, not a sensitivity list, and not anywhere it is driven
        # from - an assignment target, or a port that may be an output.
        target = None
        child, parent = node, node.parent
        while parent is not None:
            kind = _kind(parent)
            if kind in SKIP_CONTEXTS | UNCASTABLE_CONTEXTS or "Event" in kind:
                return None
            if kind in SIGN_KINDS:
                if parent.left is child:
                    return None
                target = target or names_in(parent.left)
            child, parent = parent, parent.parent

        # In a clocked block anything may be read. Outside one, reading a
        # signal that logic drives can close a combinational loop.
        clocked = clocked_block(node) is not None

        def allowed(other, like):
            if like is None or other == name or like["like"] != shape["like"]:
                return False
            if not visible(like):
                return False
            if other in edges.get(module, ()) or other in (target or ()):
                return False
            # An input is driven from outside the module, whatever it is
            # connected to inside it.
            if clocked or like["direction"] == "input":
                return True
            return other not in driven.get(module, ()) and like["direction"] != "output"

        candidates = [
            (abs(like["order"] - shape["order"]), like["order"], other)
            for (owner, other), like in declared.items()
            if owner == module and allowed(other, like)
        ]
        if not candidates:
            return None
        substitute = min(candidates)[2]

        start, end = token.start.offset, token.end.offset

        # Reported in the expression it is read in, which says where the wrong
        # signal ended up.
        shown = node.parent
        while shown is not None and not _kind(shown).endswith(("Expression", "SelectName")):
            shown = shown.parent
        if shown is None or not in_file(shown):
            shown = node
        around = shown.sourceRange.start.offset
        original = src[around : shown.sourceRange.end.offset]
        mutated = original[: start - around] + substitute + original[end - around :]

        return {
            "type": SIGNAL,
            "line": _line_of(src, start),
            "start": start,
            "end": end,
            "op_start": start,
            "op_end": end,
            "operator": name,
            "mutated_operator": substitute,
            "original": " ".join(original.split()),
            "mutated": " ".join(mutated.split()),
            "_edits": [(start, end, substitute)],
        }

    def visit(node):
        kind = _kind(node)

        # One node can carry more than one defect. A nonblocking assignment to a
        # signed register is a candidate for both sign and pipeline, and they
        # are different bugs, so both are offered.
        found = []
        if kind in SIGN_KINDS and SIGN in types:
            found.append(sign_site(node))
        if kind == PIPELINE_KIND and PIPELINE in types:
            found.append(pipeline_site(node))
        if kind == ARRAY_KIND and {ARRAY_PACKED, ARRAY_UNPACKED} & set(types):
            found.append(array_site(node))
        if kind == WIDTH_KIND and WIDTH in types:
            found.append(width_site(node))
        if kind in CONDITION_KINDS and CONDITION in types:
            found.extend(condition_sites(node))
        if kind == STATEMENT_KIND and STATEMENT in types:
            found.append(statement_site(node))
        if kind in OPERAND_KINDS and OPERAND in types:
            found.append(operand_site(node))
        if kind == BLOCKING_KIND and BLOCKING in types:
            found.append(assignment_site(node, BLOCKING, "="))
        if kind == NONBLOCKING_KIND and NONBLOCKING in types:
            found.append(assignment_site(node, NONBLOCKING, "<="))
        if kind in CONSTANT_KINDS and CONSTANT in types:
            found.append(constant_site(node))
        if kind == CASE_KIND and CASE in types:
            found.extend(case_sites(node))
        if kind == CONCAT_KIND and CONCAT in types:
            found.extend(concat_sites(node))
        if kind in SIGNAL_KINDS and SIGNAL in types:
            found.append(signal_site(node))
        if kind in wanted and not SKIP_CONTEXTS & set(_ancestors(node)):
            for group, new_op in wanted[kind]:
                found.append(operator_site(node, kind, group, new_op))

        for site in found:
            if site is None:
                continue
            # A site may name its own kind, where one syntax node gives rise to
            # defects of more than one sort and each should have its turn.
            site.update(
                {"kind": site.get("kind", kind), "module": _enclosing_module(node), "file": path}
            )
            sites.append(site)

    tree.root.visit(visit)
    return src, _unique(sites)


def _signature(site: dict) -> tuple:
    """
    Return what makes a site's mutant distinct from every other site's.

    :param site: A candidate mutation site.
    :type site: dict
    :return: A hashable identity for the mutant the site would produce.
    :rtype: tuple
    """
    edits = site.get("_edits")
    if edits is not None:
        return (site["file"], tuple(sorted(edits)))

    # A pipeline site carries no edits until it has been numbered, because the
    # register it delays through is named after the mutation. The statement it
    # rewrites identifies it just as well.
    return (site["file"], site["type"], site["start"], site["end"])


def _unique(sites: list[dict]) -> list[dict]:
    """
    Drop any site that would produce a mutant another site already produces.

    One expression can be reached by more than one generator. A comparison
    inside a conditional expression that is itself the predicate of an if is
    offered once by each, and the second copy is the same mutant built twice: a
    simulation spent for nothing, and a second entry padding the score.

    :param sites: Candidate sites, in the order they were found.
    :type sites: list[dict]
    :return: The sites, the first of each duplicate kept.
    :rtype: list[dict]
    """
    seen = set()
    unique = []
    for site in sites:
        signature = _signature(site)
        if signature in seen:
            continue
        seen.add(signature)
        unique.append(site)
    return unique


def _interleave(queues: list[list[dict]]) -> list[dict]:
    """
    Take one from the front of each queue in turn until all are empty.

    :param queues: Queues to interleave. Consumed in place.
    :type queues: list[list[dict]]
    :return: The interleaved sites.
    :rtype: list[dict]
    """
    out: list[dict] = []
    while any(queues):
        for queue in queues:
            if queue:
                out.append(queue.pop(0))
    return out


def preference_order(sites: list[dict], types: list[str]) -> list[dict]:
    """
    Order the candidate sites so that variety comes before repetition.

    Defects of one sort tend to cluster - a file will have a run of adds long
    before its first comparison - so taking them in source order can exhaust the
    budget on a single class and never reach the rest. Instead every class is
    represented before any class appears twice, and within a class every
    operator is used before any operator is used twice. Classes are offered in
    the order they were asked for, and sites in source order within an operator,
    so the result is fully determined.

    :param sites: Candidate sites.
    :type sites: list[dict]
    :param types: Mutation classes, in the order they were requested.
    :type types: list[str]
    :return: The sites, most worth generating first.
    :rtype: list[dict]
    """
    grouped: dict[str, dict[str, list[dict]]] = {}
    for site in sorted(sites, key=lambda s: (s["file"], s["start"])):
        grouped.setdefault(site["type"], {}).setdefault(site["kind"], []).append(site)

    ordered = sorted(grouped, key=lambda t: types.index(t) if t in types else len(types))
    return _interleave([_interleave(list(grouped[t].values())) for t in ordered])


def select_sites(
    sites: list[dict], count: int | None, seed: int | None, types: list[str]
) -> list[dict]:
    """
    Reduce the candidate sites to the requested number of mutations.

    :param sites: Candidate sites in source order.
    :type sites: list[dict]
    :param count: Maximum number of mutations to generate, or None for all.
    :type count: int | None
    :param seed: Seed for random selection. If None the sites are taken in the
                 order :func:`preference_order` puts them in.
    :type seed: int | None
    :param types: Mutation classes, in the order they were requested.
    :type types: list[str]
    :return: The selected sites, in source order, numbered from 1.
    :rtype: list[dict]
    """
    chosen = list(sites)
    if count is not None and count < len(chosen):
        if seed is not None:
            chosen = random.Random(seed).sample(chosen, count)
        else:
            chosen = preference_order(chosen, types)[:count]

    chosen.sort(key=lambda s: (s["file"], s["start"]))
    for number, site in enumerate(chosen, start=1):
        site["id"] = number

        # A pipeline defect needs a register, and it is named after the mutation
        # so that the numbering has to be settled first.
        pipe = site.pop("_pipeline", None)
        if pipe is not None:
            register = f"avl_pipe_{number}"
            site["register"] = register
            site["_edits"] = [
                (
                    pipe["decl_at"],
                    pipe["decl_at"],
                    PIPELINE_DECL.format(
                        target=pipe["target"],
                        reg=register,
                        indent=pipe["indent"],
                    ),
                ),
                (
                    site["start"],
                    site["end"],
                    PIPELINE_STMT.format(reg=register, rhs=pipe["rhs"], target=pipe["target"]),
                ),
            ]

    return chosen


def apply_mutation(src: str, site: dict) -> str:
    """
    Return the source with exactly one mutation applied.

    An operator mutation is a single splice over the operator token. A pipeline
    mutation also inserts the register it delays through, so a site carries a
    list of edits rather than just one.

    :param src: The original source text.
    :type src: str
    :param site: The mutation site to apply.
    :type site: dict
    :return: The mutated source text.
    :rtype: str
    """
    out: list[str] = []
    pos = 0
    touched: list[tuple[int, int]] = []
    delta = 0
    for start, end, text in sorted(site["_edits"]):
        out.append(src[pos:start])
        out.append(text)
        pos = end
        touched.append((start + delta, start + delta + len(text)))
        delta += len(text) - (end - start)
    out.append(src[pos:])

    return _mark("".join(out), touched, explain(site))


def explain(site: dict) -> str:
    """
    Return the one line description that goes in the marker comment.

    :param site: The mutation site.
    :type site: dict
    :return: What was done, and to what.
    :rtype: str
    """
    return f"{site['type']}: {site['original']} -> {site['mutated']}"


def _comment_at(line: str) -> int:
    """
    Return where a marker should be inserted on a line.

    A trailing line comment would swallow anything put after it, so the marker
    goes in front of one if there is one, and at the end of the line otherwise.

    :param line: The line of source.
    :type line: str
    :return: The index to insert at.
    :rtype: int
    """
    quoted = False
    for i, char in enumerate(line):
        if char == '"' and (i == 0 or line[i - 1] != "\\"):
            quoted = not quoted
        elif not quoted and line.startswith("//", i):
            return len(line[:i].rstrip()) if line[:i].strip() else i
    return len(line.rstrip())


def _mark(text: str, touched: list[tuple[int, int]], why: str) -> str:
    """
    Put a marker comment on every line a mutation changed.

    A mutant is ordinary RTL, which makes it easy to mistake for the golden
    source when one turns up in a debugger or a waveform. The marker says which
    lines are not the design.

    :param text: The mutated source.
    :type text: str
    :param touched: Ranges of the mutated source that the edits wrote.
    :type touched: list[tuple[int, int]]
    :param why: The description to put in the comment.
    :type why: str
    :return: The mutated source, with the changed lines marked.
    :rtype: str
    """
    lines = text.split("\n")
    starts: list[int] = []
    pos = 0
    for line in lines:
        starts.append(pos)
        pos += len(line) + 1

    marked: set[int] = set()
    for lo, hi in touched:
        for number, line in enumerate(lines):
            begin, finish = starts[number], starts[number] + len(line)

            # A deletion - the unary class removes its operator rather than
            # swapping it - leaves nothing behind to overlap, so it is the line
            # it was taken from that changed.
            if lo == hi:
                if begin <= lo <= finish:
                    marked.add(number)
                continue

            if begin >= hi or finish <= lo:
                continue
            # An insertion that runs on past the end of a line leaves only
            # whitespace behind on the next one; that line did not change.
            if not text[max(lo, begin) : min(hi, finish)].strip():
                continue
            marked.add(number)

    comment = MUTATION_COMMENT.format(why=why)
    for number in marked:
        at = _comment_at(lines[number])
        lines[number] = f"{lines[number][:at]}  {comment}{lines[number][at:]}"

    return "\n".join(lines)


def _shift(site: dict, offset: int) -> int:
    """
    Return how far an offset moves once the mutation's edits are applied.

    :param site: The mutation site.
    :type site: dict
    :param offset: An offset into the golden source.
    :type offset: int
    :return: The number of characters the offset moves by.
    :rtype: int
    """
    return sum(len(t) - (e - s) for s, e, t in site["_edits"] if s < offset)


def prepare_output(outdir: Path) -> None:
    """
    Make the output directory ready to be written into, clearing what is there.

    The directory is emptied on every run, so the tool refuses to touch one it
    did not write. ``--output`` is a path like any other, and a path typed one
    directory too high would otherwise take the design down with the mutants.

    :param outdir: Directory to write the mutant subdirectories into.
    :type outdir: Path
    """
    if outdir.exists():
        if not outdir.is_dir():
            sys.exit(f"{outdir}: --output exists and is not a directory")

        if not (outdir / OUTPUT_MARKER).exists():
            sys.exit(
                f"{outdir}: --output already exists and was not written by avl-mutation-testing.\n"
                "  The output directory is emptied on every run, so this one is left alone.\n"
                "  Point --output somewhere else, or remove the directory yourself first."
            )

        shutil.rmtree(outdir)

    outdir.mkdir(parents=True)
    (outdir / OUTPUT_MARKER).write_text(OUTPUT_MARKER_TEXT)


def write_mutants(sources: dict[str, str], sites: list[dict], outdir: Path) -> None:
    """
    Write one complete copy of the design per mutation.

    Every source file is copied into each mutant directory so that the build
    only has to swap one include path; the file that owns the mutation is the
    only one that differs from the golden source.

    :param sources: Source text keyed by path, as given on the command line.
    :type sources: dict[str, str]
    :param sites: The selected mutation sites.
    :type sites: list[dict]
    :param outdir: Directory to write the mutant subdirectories into.
    :type outdir: Path
    """
    for site in sites:
        target = outdir / str(site["id"])
        target.mkdir(parents=True, exist_ok=True)
        for path, src in sources.items():
            text = apply_mutation(src, site) if path == site["file"] else src
            (target / Path(path).name).write_text(text)


# Equivalence check. The two designs are built into a miter whose assert holds
# only while their outputs agree, and the SAT solver is asked to break it.
#
# Finding a counterexample proves the mutant behaves differently, which is the
# answer worth having and the only one that is sound. Failing to find one within
# the unrolling bound does not prove equivalence, so that outcome is reported as
# equivalent-within-N-cycles rather than as a proof.
EQUIV_SCRIPT = """
{read_gold}
prep -top {top} -flatten
async2sync
design -stash gold
{read_gate}
prep -top {top} -flatten
async2sync
design -stash gate
design -copy-from gold -as gold {top}
design -copy-from gate -as gate {top}
miter -equiv -flatten -make_assert gold gate miter
hierarchy -top miter
sat -prove-asserts -seq {cycles} -set-init-zero miter
"""

# "no model found" means the solver could not make the outputs differ.
EQUIV_VERDICT = re.compile(r"model found: (FAIL|SUCCESS)!")

DIFFERENT = "different"
EQUIVALENT = "equivalent"
UNKNOWN = "unknown"
TIMEOUT = "timeout"
SKIPPED = "skipped"


def yosys_available() -> bool:
    """
    Return whether yosys can be found on PATH.

    :return: True if yosys is installed.
    :rtype: bool
    """
    return shutil.which("yosys") is not None


def check_equivalence(
    sources: list[str], mutant_dir: Path, top: str, cycles: int, timeout: int
) -> str:
    """
    Ask yosys whether a mutant behaves differently from the golden design.

    :param sources: The golden source files.
    :type sources: list[str]
    :param mutant_dir: Directory holding this mutant's copy of the sources.
    :type mutant_dir: Path
    :param top: Name of the top module to compare.
    :type top: str
    :param cycles: How many cycles to unroll the miter over.
    :type cycles: int
    :param timeout: Seconds to allow the solver before giving up.
    :type timeout: int
    :return: One of DIFFERENT, EQUIVALENT, UNKNOWN or TIMEOUT.
    :rtype: str
    """
    script = EQUIV_SCRIPT.format(
        read_gold="\n".join(f"read_verilog -sv {Path(s).resolve()}" for s in sources),
        read_gate="\n".join(
            f"read_verilog -sv {(mutant_dir / Path(s).name).resolve()}" for s in sources
        ),
        top=top,
        cycles=cycles,
    )

    try:
        done = subprocess.run(
            ["yosys", "-p", script],
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return TIMEOUT
    except OSError:
        return UNKNOWN

    found = EQUIV_VERDICT.findall(done.stdout + done.stderr)
    if not found:
        return UNKNOWN
    return DIFFERENT if found[-1] == "FAIL" else EQUIVALENT


def run_equivalence(
    sources: list[str], sites: list[dict], outdir: Path, top: str | None, cycles: int, timeout: int
) -> None:
    """
    Record an equivalence verdict on every mutation, in place.

    A mutant that cannot be told apart from the golden design is dead weight: no
    testbench can ever catch it, so it would be reported as a survivor and read
    as a hole in the verification that is not really there.

    :param sources: The golden source files.
    :type sources: list[str]
    :param sites: The selected mutation sites.
    :type sites: list[dict]
    :param outdir: Directory holding the mutant subdirectories.
    :type outdir: Path
    :param top: Top module to compare, or None to use the mutated module.
    :type top: str | None
    :param cycles: How many cycles to unroll the miter over.
    :type cycles: int
    :param timeout: Seconds to allow the solver per mutation.
    :type timeout: int
    """
    print("\nEquivalence (yosys)")
    for site in sites:
        verdict = check_equivalence(
            sources, outdir / str(site["id"]), top or site["module"], cycles, timeout
        )
        site["equivalence"] = verdict

        note = {
            DIFFERENT: "differs from the golden design",
            EQUIVALENT: f"no difference within {cycles} cycles - cannot ever be detected",
            UNKNOWN: "yosys could not decide",
            TIMEOUT: f"gave up after {timeout}s",
        }[verdict]
        print(f"  {site['id']:>3}  {verdict:<11} {note}")

    equivalent = [s for s in sites if s["equivalence"] == EQUIVALENT]
    if equivalent:
        print(
            f"\n  {len(equivalent)} mutation(s) look equivalent and are excluded from the score.\n"
            "  Raise --equiv-cycles if you think the difference needs longer to show."
        )


REPORT_TEMPLATE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>AVL Mutation Report</title>
<style>
:root {
  --navy: #0b2c52;
  --blue: #4a82c4;
  --blue-pale: #eef4fc;
  --grey: #838383;
  --grey-dark: #45505c;
  --bg: #eef1f5;
  --panel: #ffffff;
  --border: #dde3ea;
  --text: #26313d;
  --good: #1f7a44;
  --good-bg: #e6f4ec;
  --bad: #a3341f;
  --bad-bg: #fbeae6;
  --warn: #8a6100;
  --warn-bg: #fdf3e0;
}
* { box-sizing: border-box; }
html, body {
  margin: 0;
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
  color: var(--text);
  background: var(--bg);
}
.app-header {
  display: flex; align-items: center; gap: 0.75rem;
  padding: 0.75rem 1.25rem; background: var(--panel);
  border-bottom: 1px solid var(--border);
  box-shadow: 0 1px 4px rgba(20, 30, 50, 0.06);
  flex-wrap: wrap;
}
.app-header img { height: 34px; width: auto; display: block; }
.app-header h1 { font-size: 1.05rem; font-weight: 600; margin: 0; }
.wrap { max-width: 1100px; margin: 0 auto; padding: 1.25rem; }
.lede { color: var(--grey-dark); font-size: 0.9rem; line-height: 1.5; max-width: 70ch; }
.cards { display: flex; flex-wrap: wrap; gap: 0.75rem; margin: 1.25rem 0; }
.card {
  background: var(--panel); border: 1px solid var(--border); border-radius: 6px;
  padding: 0.6rem 0.9rem; min-width: 8rem;
}
.card .n { font-size: 1.5rem; font-weight: 600; color: var(--navy); }
.card .l { font-size: 0.75rem; color: var(--grey); text-transform: uppercase; letter-spacing: 0.04em; }
.panel {
  background: var(--panel); border: 1px solid var(--border);
  border-radius: 6px; margin-bottom: 1rem; overflow: hidden;
}
.panel-header {
  display: flex; align-items: baseline; gap: 0.6rem; flex-wrap: wrap;
  padding: 0.6rem 0.9rem; background: var(--blue-pale);
  border-bottom: 1px solid var(--border);
}
.panel-header .id {
  font-weight: 700; color: var(--panel); background: var(--navy);
  border-radius: 4px; padding: 0.05rem 0.45rem; font-size: 0.85rem;
}
.panel-header .where { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 0.85rem; }
.panel-header .type {
  font-size: 0.72rem; text-transform: uppercase; letter-spacing: 0.05em;
  color: var(--grey-dark); border: 1px solid var(--border);
  border-radius: 10px; padding: 0.05rem 0.5rem; background: var(--panel);
}
.verdict { margin-left: auto; font-size: 0.78rem; font-weight: 600; border-radius: 10px; padding: 0.1rem 0.6rem; }
.v-different { color: var(--good); background: var(--good-bg); }
.v-equivalent { color: var(--bad); background: var(--bad-bg); }
.v-unknown, .v-timeout, .v-skipped { color: var(--warn); background: var(--warn-bg); }
.body { padding: 0.9rem; }
.change {
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: 0.9rem; margin-bottom: 0.7rem;
}
.change .op { font-weight: 700; padding: 0 0.15rem; border-radius: 3px; }
.change .from .op { background: var(--good-bg); color: var(--good); }
.change .to .op { background: var(--bad-bg); color: var(--bad); }
.note { font-size: 0.85rem; color: var(--grey-dark); line-height: 1.5; margin: 0 0 0.7rem; }
pre.src {
  margin: 0; padding: 0.6rem 0; overflow-x: auto; background: #fbfcfe;
  border: 1px solid var(--border); border-radius: 4px;
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: 0.82rem; line-height: 1.45;
}
pre.src .ln { display: inline-block; width: 3.5rem; padding-right: 0.8rem; text-align: right; color: var(--grey); user-select: none; }
pre.src .row { display: block; padding: 0 0.6rem; white-space: pre; }
pre.src .row.del { background: var(--good-bg); }
pre.src .row.add { background: var(--bad-bg); }
pre.src .row .mark { display: inline-block; width: 1rem; font-weight: 700; }
pre.src .row.del .mark { color: var(--good); }
pre.src .row.add .mark { color: var(--bad); }
pre.src .row .op { font-weight: 700; text-decoration: underline; }
footer { color: var(--grey); font-size: 0.78rem; padding: 0 1.25rem 2rem; max-width: 1100px; margin: 0 auto; }
footer code { background: var(--panel); border: 1px solid var(--border); border-radius: 3px; padding: 0.05rem 0.3rem; }
</style>
</head>
<body>
<header class="app-header">
  __LOGO__
  <h1>AVL Mutation Report</h1>
</header>
<div class="wrap">
  <p class="lede">
    Mutation testing measures the <strong>testbench</strong>, not the design. Each
    mutation below is an artificial bug written into a standalone copy of the RTL.
    Re-run the existing tests against each one: a mutation the tests still pass is
    a class of bug the verification environment cannot catch.
  </p>
  <div class="cards">__CARDS__</div>
  __MUTATIONS__
</div>
<footer>
  __SOURCES__<br>
  Generated by <code>avl-mutation-testing</code> on __WHEN__.
</footer>
</body>
</html>
"""


def _line_of(src: str, offset: int) -> int:
    """
    Return the 1 based line number an offset falls on.

    :param src: The source text.
    :type src: str
    :param offset: Byte offset into the source.
    :type offset: int
    :return: The line number.
    :rtype: int
    """
    return src.count("\n", 0, offset) + 1


def _render_lines(src: str, numbers, mark: str, css: str, op: tuple[int, int] | None) -> str:
    """
    Render the given source lines as rows of the snippet.

    The lines need not be contiguous. A pipeline mutation changes a statement
    and declares a register well above it, and showing everything in between
    would bury the two lines that matter.

    :param src: The source text the lines come from.
    :type src: str
    :param numbers: Line numbers to render, 1 based.
    :type numbers: iterable[int]
    :param mark: Gutter marker, "-", "+" or a space.
    :type mark: str
    :param css: Extra class for the rows, "del", "add" or "".
    :type css: str
    :param op: Offsets of the operator to underline, or None.
    :type op: tuple[int, int] | None
    :return: The rendered rows.
    :rtype: str
    """
    lines = src.split("\n")
    starts = []
    pos = 0
    for line in lines:
        starts.append(pos)
        pos += len(line) + 1

    rows = []
    for number in numbers:
        if not 1 <= number <= len(lines):
            continue
        text = lines[number - 1]
        base = starts[number - 1]

        if op is not None and base <= op[0] < base + len(text):
            lo, hi = op[0] - base, op[1] - base
            body = (
                html.escape(text[:lo])
                + f'<span class="op">{html.escape(text[lo:hi])}</span>'
                + html.escape(text[hi:])
            )
        else:
            body = html.escape(text)

        rows.append(
            f'<span class="row {css}"><span class="ln">{number}</span>'
            f'<span class="mark">{mark}</span>{body}</span>'
        )
    return "".join(rows)


def _snippet(src: str, site: dict, context: int = 3) -> str:
    """
    Render the mutated lines in context, golden above mutant.

    :param src: The golden source text.
    :type src: str
    :param site: The mutation site.
    :type site: dict
    :param context: Unchanged lines to show either side.
    :type context: int
    :return: The rendered snippet.
    :rtype: str
    """
    mutated = apply_mutation(src, site)
    first = _line_of(src, site["start"])
    last = _line_of(src, site["end"])

    # Every changed line of the mutant carries the marker comment, so the marker
    # is what says which lines to show. It is also steadier than counting
    # offsets, which the markers themselves shift.
    marked = [n for n, line in enumerate(mutated.split("\n"), start=1) if MUTATION_MARK in line]

    highlight = None
    if site["op_start"] is not None:
        highlight = (site["op_start"], site["op_end"])

    return (
        '<pre class="src">'
        + _render_lines(src, range(first - context, first), " ", "", None)
        + _render_lines(src, range(first, last + 1), "-", "del", highlight)
        + _render_lines(mutated, marked or range(first, last + 1), "+", "add", None)
        + _render_lines(src, range(last + 1, last + context + 1), " ", "", None)
        + "</pre>"
    )


def write_report(path: Path, sources: dict[str, str], sites: list[dict], types: list[str]) -> None:
    """
    Write the HTML report explaining every mutation.

    :param path: File to write.
    :type path: Path
    :param sources: Source text keyed by path.
    :type sources: dict[str, str]
    :param sites: The selected mutation sites.
    :type sites: list[dict]
    :param types: The mutation classes that were searched.
    :type types: list[str]
    """
    from avl.tools.coverage_analysis import logo

    counts = Counter(s["type"] for s in sites)
    verdicts = Counter(s.get("equivalence", SKIPPED) for s in sites)

    cards = [f'<div class="card"><div class="n">{len(sites)}</div><div class="l">mutations</div></div>']
    for group in types:
        if counts[group]:
            cards.append(
                f'<div class="card"><div class="n">{counts[group]}</div><div class="l">{group}</div></div>'
            )
    if verdicts[DIFFERENT]:
        cards.append(
            f'<div class="card"><div class="n">{verdicts[DIFFERENT]}</div><div class="l">proved different</div></div>'
        )
    if verdicts[EQUIVALENT]:
        cards.append(
            f'<div class="card"><div class="n">{verdicts[EQUIVALENT]}</div><div class="l">equivalent</div></div>'
        )

    explain = {
        DIFFERENT: "yosys found an input sequence that tells this mutant apart from the "
                   "golden design, so a testbench that exercises this logic can catch it.",
        EQUIVALENT: "yosys could not tell this mutant apart from the golden design. No "
                    "testbench can catch what does not change behaviour, so a survivor "
                    "here is not a verification hole. Excluded from the score.",
        UNKNOWN: "yosys could not decide. Treat the result from simulation with care.",
        TIMEOUT: "the solver ran out of time. Treat the result from simulation with care.",
        SKIPPED: "not checked. Install yosys to have each mutation proved different from "
                 "the golden design before it is simulated.",
    }

    blocks = []
    for site in sites:
        verdict = site.get("equivalence", SKIPPED)
        original, mutated = html.escape(site["original"]), html.escape(site["mutated"])
        op_from, op_to = html.escape(site["operator"]), html.escape(site["mutated_operator"] or "removed")

        blocks.append(f"""
  <section class="panel">
    <div class="panel-header">
      <span class="id">{site['id']}</span>
      <span class="where">{html.escape(Path(site['file']).name)}:{site['line']}</span>
      <span class="type">{html.escape(site['type'])}</span>
      <span class="verdict v-{verdict}">{verdict}</span>
    </div>
    <div class="body">
      <div class="change">
        <span class="from">{original}</span> &rarr;
        <span class="to">{mutated}</span>
        &nbsp;<span style="color:var(--grey)">({op_from} &rarr; {op_to})</span>
      </div>
      <p class="note">{explain[verdict]}</p>
      {_snippet(sources[site['file']], site)}
    </div>
  </section>""")

    listed = ", ".join(html.escape(p) for p in sources)
    html_text = (
        REPORT_TEMPLATE.replace("__LOGO__", logo)
        .replace("__CARDS__", "".join(cards))
        .replace("__MUTATIONS__", "".join(blocks))
        .replace("__SOURCES__", f"Mutated from {listed}, searching for {html.escape(','.join(types))}.")
        .replace("__WHEN__", datetime.now().strftime("%Y-%m-%d %H:%M"))
    )

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(html_text)


def report_sites(sites: list[dict]) -> None:
    """
    Print the mutation catalogue.

    :param sites: The selected mutation sites.
    :type sites: list[dict]
    """
    if not sites:
        print("No mutation sites found.")
        return

    # A design split across several files has file names of different lengths,
    # so the columns are sized to what is actually there.
    where = {s["id"]: f"{Path(s['file']).name}:{s['line']}" for s in sites}
    place = max(len(w) for w in where.values())
    width = max(len(s["original"]) for s in sites)
    group = max([len(s["type"]) for s in sites] + [8])

    for site in sites:
        print(
            f"  {site['id']:>3}  {where[site['id']]:<{place}} "
            f"{site['type']:<{group}} {site['original']:<{width}}  ->  {site['mutated']}"
        )
    print(f"\n{len(sites)} mutation(s)")


# An AVL log record, e.g. "  1800.00ns ERROR    sb   Field "result" ...". AVL
# logs an error and keeps going rather than aborting the test, so the log is
# where a scoreboard mismatch shows up; only fatal and critical stop the run.
LOG_RECORD = re.compile(r"^\s*\S+ns\s+(ERROR|CRITICAL|FATAL)\b", re.MULTILINE)


def _detected(results: Path, output: str) -> bool:
    """
    Return whether a run noticed anything wrong with the design.

    A mutant counts as detected if the testbench logged an error, if cocotb
    recorded a test failure, or if the run did not complete at all. The first of
    those is the usual one: an AVL scoreboard mismatch is an ERROR record, and
    AVL does not turn that into a cocotb failure by itself.

    :param results: Path to the cocotb results XML file.
    :type results: Path
    :param output: Combined stdout and stderr of the simulation.
    :type output: str
    :return: True if the run reported a problem or did not complete.
    :rtype: bool
    """
    if LOG_RECORD.search(output):
        return True

    if not results.exists():
        return True

    try:
        root = ET.parse(results).getroot()
    except ET.ParseError:
        return True

    return any(case.find("failure") is not None for case in root.iter("testcase"))


def grade(catalogue: Path, make: str, results: Path, var: str, cwd: Path, archive: Path | None) -> int:
    """
    Build and run the testbench once per mutation and report which were caught.

    The golden run comes first. If the testbench cannot pass the unmutated
    design there is nothing to measure, so that is a hard error.

    :param catalogue: Path to the JSON catalogue written by the generate step.
    :type catalogue: Path
    :param make: The make command used to run a single simulation.
    :type make: str
    :param results: Path to the cocotb results file, relative to ``cwd``.
    :type results: Path
    :param var: Make variable carrying the mutant to build.
    :type var: str
    :param cwd: Directory to run make in.
    :type cwd: Path
    :return: Process exit status; non-zero if any mutation survived.
    :rtype: int
    """
    sites = json.loads(catalogue.read_text())

    def run(mutant: int, name: str) -> bool:
        (cwd / results).unlink(missing_ok=True)
        done = subprocess.run(
            f"{make} {var}={mutant}",
            shell=True,
            cwd=cwd,
            env=dict(os.environ),
            capture_output=True,
            text=True,
        )
        output = done.stdout + done.stderr

        # Keep each run's log and results so a surprising verdict can be looked
        # into afterwards without re-running the campaign.
        if archive is not None:
            target = archive / name
            target.mkdir(parents=True, exist_ok=True)
            (target / "sim.log").write_text(output)
            if (cwd / results).exists():
                shutil.copyfile(cwd / results, target / results.name)

        return _detected(cwd / results, output)

    print(f"Mutation regression: {len(sites)} mutation(s)\n")

    print("Golden design")
    if run(0, "golden"):
        print("  FAILED - the testbench does not pass the unmutated design.")
        print("  Fix that first; every mutant would otherwise score as detected.")
        if archive is not None:
            print(f"  Log: {archive / 'golden' / 'sim.log'}")
        return 2
    print("  passed\n")

    survivors = []
    equivalent = []
    places = {s["id"]: f"{Path(s['file']).name}:{s['line']}" for s in sites}
    place = max([len(p) for p in places.values()] + [len("WHERE")])
    width = max(len(f"{s['original']} -> {s['mutated']}") for s in sites) if sites else 0

    header = f"  {'ID':>3}  {'WHERE':<{place}} {'MUTATION':<{width}}  STATUS"
    print(header)
    print("  " + "-" * (len(header) - 2))

    for site in sites:
        caught = run(site["id"], str(site["id"]))
        change = f"{site['original']} -> {site['mutated']}"

        # A mutant yosys could not tell apart from the golden design is not a
        # hole in the testbench - there is nothing there to catch - so it is
        # called out separately and left out of the score.
        if not caught and site.get("equivalence") == EQUIVALENT:
            status = "EQUIVALENT"
            equivalent.append(site)
        elif caught:
            status = "DETECTED"
        else:
            status = "SURVIVED"
            survivors.append(site)

        print(f"  {site['id']:>3}  {places[site['id']]:<{place}} {change:<{width}}  {status}")

    scored = len(sites) - len(equivalent)
    detected = scored - len(survivors)
    score = 100.0 * detected / scored if scored else 100.0

    print("  " + "-" * (len(header) - 2))
    print(
        f"  {detected} detected, {len(survivors)} survived"
        + (f", {len(equivalent)} equivalent (not scored)" if equivalent else "")
    )
    print(f"  Score {score:.1f}% ({detected}/{scored})")

    if archive is not None:
        print(f"\n  Logs: {archive}/<id>/sim.log")

    # Written beside the catalogue so that whatever runs the campaign can read
    # the outcome rather than parse it back out of the log.
    (catalogue.parent / "summary.json").write_text(
        json.dumps(
            {
                "mutations": len(sites),
                "detected": detected,
                "survived": len(survivors),
                "equivalent": len(equivalent),
                "scored": scored,
                "score": round(score, 1),
            },
            indent=2,
        )
        + "\n"
    )

    if survivors:
        print("\nSurvivors are holes in the testbench:")
        for site in survivors:
            print(f"  {Path(site['file']).name}:{site['line']}  {site['original']} -> {site['mutated']}")
        return 1
    return 0


def main():
    parser = argparse.ArgumentParser(description="Generate RTL mutations and grade the testbench that should catch them.")
    parser.add_argument("--source", nargs="+", type=str, help="SystemVerilog source file(s) to mutate.")
    parser.add_argument("--output", type=str, help="Directory to write the mutants into.", default="mutants")
    parser.add_argument("--count", type=int, help="Number of mutations to generate. Default is all candidates.", default=None)
    parser.add_argument(
        "--types",
        type=str,
        help=f"Comma separated mutation classes: {','.join(ALL_TYPES)}. Default is all.",
        default=",".join(ALL_TYPES),
    )
    parser.add_argument("--seed", type=int, help="Seed for random site selection. Default takes the first --count in source order.", default=None)
    parser.add_argument("--json", type=str, help="Write the mutation catalogue to this JSON file.", default=None)
    parser.add_argument("--html", type=str, help="HTML report explaining the mutations. Default <output>/mutations.html.", default=None)
    parser.add_argument("--no-equiv", action="store_true", help="Skip the yosys equivalence check even if yosys is installed.")
    parser.add_argument("--equiv-cycles", type=int, help="Cycles to unroll the equivalence miter over. Default 8.", default=8)
    parser.add_argument("--equiv-timeout", type=int, help="Seconds to allow the solver per mutation. Default 60.", default=60)
    parser.add_argument("--top", type=str, help="Top module to compare. Default is the module the mutation is in.", default=None)
    parser.add_argument("--list", action="store_true", help="List the mutation sites without writing anything.")
    parser.add_argument("--list-types", action="store_true", help="List the available mutation classes and exit.")
    parser.add_argument("--grade", action="store_true", help="Build and run the testbench once per mutation and report which were caught.")
    parser.add_argument("--make", type=str, help="Command used to run one simulation when grading.", default="make sim")
    parser.add_argument("--directory", type=str, help="Directory to run make in when grading.", default=".")
    parser.add_argument("--results", type=str, help="cocotb results file inspected when grading.", default="results.xml")
    parser.add_argument("--var", type=str, help="Make variable naming the mutant to build.", default="AVL_MUTANT")
    parser.add_argument("--archive", type=str, help="Directory to keep each run's log and results in when grading.", default=None)

    args = parser.parse_args()

    if args.list_types:
        for group, ops in MUTATIONS.items():
            print(f"{group}:")
            for kind, (old, new) in ops.items():
                arrow = f"{old} -> {new}" if new else f"{old} -> (removed)"
                print(f"  {arrow:<18} {kind}")
            for line in TYPO_NOTES.get(group, ()):
                print(f"    {line}")
        print(f"{PIPELINE}:")
        print(f"  {'<= (+1 cycle)':<18} {PIPELINE_KIND}")
        print("    A registered signal gains an extra pipeline stage, so it")
        print("    arrives one cycle late. Only whole signals assigned from")
        print("    something other than a constant are eligible.")
        print(f"{ARRAY_PACKED}:")
        print(f"  {'[W-1:0] -> [0:W-1]':<18} {ARRAY_KIND}")
        print("    A packed dimension is turned around, renumbering the bits.")
        print("    Shows up wherever the signal is bit selected.")
        print(f"{ARRAY_UNPACKED}:")
        print(f"  {'[0:N-1] -> [N-1:0]':<18} {ARRAY_KIND}")
        print("    An unpacked dimension is turned around, reordering the")
        print("    elements. Shows up through assignment patterns and")
        print("    iteration order.")
        print(f"{BLOCKING}:")
        print(f"  {'x <= a;  ->  x = a;':<18} {BLOCKING_KIND}")
        print("    A nonblocking assignment becomes blocking, so whatever reads")
        print("    the target next in the same block sees the new value rather")
        print("    than the old one. Edge triggered blocks only, and only where")
        print("    the target is read again later - nowhere else can tell.")
        print(f"{NONBLOCKING}:")
        print(f"  {'x = a;  ->  x <= a;':<18} {NONBLOCKING_KIND}")
        print("    The same swap the other way. Combinational blocks are")
        print("    excluded: a nonblocking assignment there is a COMBDLY error,")
        print("    not a defect.")
        print(f"{CONDITION}:")
        print("  if (c) -> if (1'b1)  ConditionalStatement/ConditionalExpression")
        print("    A branch is held permanently open, and permanently shut, so")
        print("    each condition yields two mutations. Asks whether both arms")
        print("    are exercised and whether anything checks the consequence.")
        print(f"{STATEMENT}:")
        print(f"  {'y <= a;  ->  ;':<18} {STATEMENT_KIND}")
        print("    A registered assignment is dropped, so the register holds")
        print("    instead of updating. Clocked blocks only, where a missing")
        print("    assignment legally means retain.")
        print(f"{OPERAND}:")
        print(f"  {'a - b  ->  b - a':<18} {'non-commutative binary expressions'}")
        print("    The operands of a non-commutative operator are swapped. The")
        print("    operator is kept and the meaning reversed. Commutative")
        print("    operators are excluded; swapping those changes nothing.")
        print(f"{WIDTH}:")
        print(f"  {'[7:0] -> [6:0]':<18} {WIDTH_KIND}")
        print("    A packed declaration loses its top bit. Every reference is")
        print("    cast back to the original width and every assignment cast")
        print("    down to the new one, so only the signal itself narrows and")
        print("    the design still compiles without width warnings. Internal")
        print("    declarations with literal bounds only, and only where every")
        print("    reference can carry a cast - a bit select cannot, and nor")
        print("    can a port connection or a concatenation being assigned to.")
        print(f"{CONSTANT}:")
        print("  8'd3 -> 8'd4       integer literals")
        print("    An integer literal is changed by one: '0 becomes '1, 1'b0")
        print("    becomes 1'b1, a sized number goes up by one or down where")
        print("    that would not fit, an unsized one goes down by one or from")
        print("    zero to one. Reset values, thresholds, increments and")
        print("    tie-offs. Dimensions, ranges, parameters, bit selects,")
        print("    replication counts, loop bounds and case labels are left.")
        print(f"{CASE}:")
        print(f"  {'case item':<18} {CASE_KIND}")
        print("    The bodies of two neighbouring case items are exchanged, and")
        print("    an item is dropped so that its label takes the default. An")
        print("    item is only dropped where the case has a default.")
        print("    In casez, casex and case inside, one wildcard digit of a")
        print("    label is pinned, 4'b1??0 to 4'b10?0, so the item matches")
        print("    less than it should. Again only where there is a default.")
        print(f"{CONCAT}:")
        print(f"  {'{a, b} -> {b, a}':<18} {CONCAT_KIND}")
        print("    Two neighbouring elements of a concatenation are exchanged.")
        print("    The width of the whole is unchanged.")
        print(f"{SIGNAL}:")
        print(f"  {'a_data -> b_data':<18} {'/'.join(sorted(SIGNAL_KINDS))}")
        print("    A signal is read in place of another: the copy and paste bug.")
        print("    Each reference gets one substitute, the signal of the same")
        print("    declared type and dimensions declared nearest to it. Outside")
        print("    a clocked block the substitute is an input or a register, so")
        print("    that no combinational loop is made. Clocks and resets are")
        print("    left alone, and so is anything that is driven, not read.")
        print(f"{SIGN}:")
        print(f"  {'x = -(x)':<18} {'/'.join(sorted(SIGN_KINDS))}")
        print("    The value assigned to a signed variable is negated. Only")
        print("    variables declared signed, or of a type that is signed by")
        print("    default, are eligible.")
        return 0

    if args.grade:
        if not args.json:
            parser.error("--grade needs --json pointing at the catalogue written by the generate step")
        return grade(
            Path(args.json),
            args.make,
            Path(args.results),
            args.var,
            Path(args.directory),
            Path(args.archive) if args.archive else None,
        )

    if not args.source:
        parser.error("--source is required")

    types = [t.strip() for t in args.types.split(",") if t.strip()]
    unknown = [t for t in types if t not in ALL_TYPES]
    if unknown:
        parser.error(f"unknown mutation type(s): {','.join(unknown)}. Choose from {','.join(ALL_TYPES)}")

    sources = {}
    candidates = []
    for path in args.source:
        src, sites = find_sites(path, types)
        sources[path] = src
        candidates.extend(sites)

    selected = select_sites(candidates, args.count, args.seed, types)

    if args.count is not None and len(selected) < args.count:
        print(
            f"Warning: asked for {args.count} mutation(s) but only {len(selected)} "
            f"site(s) of type {','.join(types)} were found.",
            file=sys.stderr,
        )

    report_sites(selected)

    if args.list:
        return 0

    outdir = Path(args.output)
    prepare_output(outdir)
    write_mutants(sources, selected, outdir)

    # Prove each mutation actually changes the design before anyone spends
    # simulation time on it. Optional: without yosys the flow still works, it
    # just cannot tell a real survivor from an equivalent mutant.
    if args.no_equiv or not selected:
        for site in selected:
            site["equivalence"] = SKIPPED
    elif not yosys_available():
        for site in selected:
            site["equivalence"] = SKIPPED
        print("\nyosys not found - skipping the equivalence check.")
        print("Install it to have each mutation proved different from the golden design.")
    else:
        run_equivalence(
            list(sources), selected, outdir, args.top, args.equiv_cycles, args.equiv_timeout
        )

    report = Path(args.html) if args.html else outdir / "mutations.html"
    write_report(report, sources, selected, types)
    print(f"\nReport: {report}")

    if args.json:
        catalogue = Path(args.json)
        catalogue.parent.mkdir(parents=True, exist_ok=True)
        public = [{k: v for k, v in s.items() if not k.startswith("_")} for s in selected]
        catalogue.write_text(json.dumps(public, indent=2) + "\n")

    return 0


if __name__ == "__main__":
    sys.exit(main())
