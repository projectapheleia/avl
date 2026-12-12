.. _mutation_testing:

AVL Mutation Testing
====================

Overview
--------

AVL provides a tool to measure how well a testbench detects defects in the RTL
using `mutation testing <https://en.wikipedia.org/wiki/Mutation_testing>`_.
The tool creates modified copies of the design, called mutants, and runs the
existing testbench against each one. Each mutant contains one artificial defect,
such as replacing an addition with a subtraction or delaying a signal by one cycle.

A mutant that passes the tests is reported as a survivor. This can indicate
missing stimulus or a result that the testbench does not check. For example,
changing ``a < b`` to ``a <= b`` only changes the result when the operands are
equal. A testbench needs both stimulus that reaches this boundary and a check
that observes the difference.

The tool is exported as the ``avl-mutation-testing`` project script and is added
to your path when AVL is installed. It uses
`pyslang <https://pypi.org/project/pyslang/>`_, the Python binding to the
`slang <https://sv-lang.com/>`_ SystemVerilog front end, to locate mutation
sites in the source. pyslang is included in the AVL dependencies, so no separate
installation is needed. Sites are found in a parsed syntax tree rather than in
text, so a mutation is only ever applied to a real operator, declaration or
assignment, and never to something that merely looks like one inside a comment
or a string. The parser is used only to find the exact source span of each site;
the rewrite is a splice over that span, so the mutant keeps the formatting and
comments of the golden source and compiles on any simulator that accepts it.
Running the tests also requires a simulator and the normal testbench build
environment.

`yosys <https://yosyshq.net/yosys/>`_, an open source synthesis and formal
verification tool, is optional and used only when found on your path. The tool
asks it whether each mutant can be told apart from the golden design at all. A
mutant that cannot is dead weight: no testbench could ever catch it, so it is
reported as equivalent rather than counted as a hole in the verification.
Without yosys this stage is skipped and a surviving mutant cannot be told apart
from one that is impossible to detect. See `Equivalence Checking`_ for the
verdicts and the bounds the check works within.

Running an Example
------------------

The examples under ``examples/mutation_testing`` provide a complete flow for
generating mutants, running simulations and reporting the score. From the
repository root, run the ALU example with the following commands:

.. code-block:: shell

    $ cd examples/mutation_testing/alu
    $ make sim
    $ make mutants
    $ make mutation_regression

``make sim`` runs the golden, unmodified design. ``make mutants`` generates the
mutants and writes an HTML report to ``mutants/mutations.html``. Generation is
also a prerequisite of simulation, so the first command may already create the
mutants. ``make mutation_regression`` runs the golden design and each mutant in
turn, then reports which defects were detected. ``make mutate`` is a shorthand
for the same regression.

To run one mutant for debug, pass its ID to the simulation target:

.. code-block:: shell

    $ make sim AVL_MUTANT=2

Each example selects its mutation classes and count in ``mutation.mk``:

.. code-block:: make

    MUTATION_TYPES := arith,compare
    MUTATION_COUNT := 3

After changing these settings, run ``make clean`` before regenerating the
mutants. The generation target tracks changes to the RTL, but does not track
changes to these settings.

Every AVL example pins ``COCOTB_RANDOM_SEED=1``, in ``examples/sim.mk``, so that
a run is the same run every time. A campaign depends on it more than most: the
golden design and all mutants have to receive the same stimulus for a verdict to
mean anything. To use another seed, apply it to the whole campaign:

.. code-block:: shell

    $ make mutation_regression COCOTB_RANDOM_SEED=42

To run all the example campaigns, use ``make regression`` from
``examples/mutation_testing``. ``make list`` lists the examples and plain
``make`` displays help. The regression keeps a log for each example under
``.results/<example>.log`` and skips examples whose declared required tools are
unavailable.

Generating Mutants
------------------

The command line tool can also be used directly. To inspect the available
classes and list sites without writing any files:

.. code-block:: shell

    $ avl-mutation-testing --list-types
    $ avl-mutation-testing --source rtl/*.sv --types arith,compare --count 4 --list

To generate the selected mutants and a catalogue for the regression:

.. code-block:: shell

    $ avl-mutation-testing --source rtl/*.sv --top example_hdl \
        --types arith,compare --count 4 --output mutants --json mutants/faults.json

Each numbered directory contains a complete copy of the supplied source files,
with one defect applied to one file. The golden files are left unchanged.
Changed lines carry an ``AVL MUTATION`` comment identifying the modification.
The HTML report shows the changes in their source context, and the JSON
catalogue records the IDs, locations, modifications and equivalence verdicts.

.. code-block:: text

    mutants/
        1/                 Source files for mutant 1
        2/                 Source files for mutant 2
        faults.json        Catalogue requested with --json
        mutations.html     Source comparison and equivalence report

Use a dedicated output directory: generation removes an existing output
directory before writing the new mutants. Source files are copied using their
base names, so the supplied files must have distinct base names.

For a design containing submodules, supply all the required source files and
set ``--top`` to the design's top module. Otherwise the equivalence check uses
the module containing the mutation, which may expose a difference that is not
observable at the top of the design.

Selecting Mutation Sites
------------------------

By default, all supported classes and all candidate sites are selected.
``--types`` restricts the classes and ``--count`` limits the number of mutants.
When a limit is applied, the tool selects across classes and operators before
repeating them. The order of classes in ``--types`` determines their priority.
Within an operator, sites are selected in source order.

Adding ``--seed`` uses reproducible random sampling when the count is smaller
than the number of candidates. This seed controls site selection; the cocotb
seed controls simulation stimulus. Selected sites are sorted by file and source
position and numbered from 1, so IDs can change when the sources or selection
settings change.

Mutation Classes
----------------

.. list-table::
   :header-rows: 1
   :widths: 20 80

   * - Class
     - Modification
   * - ``arith``
     - Replaces arithmetic operators: ``+`` with ``-``, ``-`` with ``+``,
       ``*`` with ``+``, ``/`` with ``*`` and ``%`` with ``/``.
   * - ``bitwise``
     - Replaces ``&`` with ``|``, ``|`` with ``&`` and ``^`` with ``&``.
   * - ``compare``
     - Swaps ``==`` and ``!=``, ``<`` and ``<=``, or ``>`` and ``>=``.
   * - ``logical``
     - Swaps ``&&`` and ``||``.
   * - ``shift``
     - Swaps ``<<`` and ``>>``.
   * - ``unary``
     - Removes a logical ``!`` or bitwise ``~`` operator.
   * - ``logical_bitwise``
     - Writes ``&&`` as ``&``, ``||`` as ``|`` and ``!`` as ``~``, where the
       two can differ: on a vector, or where the swap regroups the expression.
   * - ``bitwise_logical``
     - Writes ``&`` as ``&&``, ``|`` as ``||`` and ``~`` as ``!``, under the
       same conditions. On a vector the result is cast back to the width the
       expression had.
   * - ``typo``
     - Swaps ``>>>`` and ``>>`` where the left operand is signed, and ``^``
       and ``~^``.
   * - ``constant``
     - Changes an integer literal by one: ``'0`` to ``'1``, ``1'b0`` to
       ``1'b1``, ``8'd3`` to ``8'd4``. Reset values are included.
   * - ``case``
     - Exchanges the bodies of two neighbouring case items, removes an
       item so that its label takes the default, and pins one wildcard digit
       of a label so that the item matches fewer encodings.
   * - ``concat``
     - Exchanges two neighbouring elements of a concatenation.
   * - ``signal``
     - Replaces a reference to a signal with a reference to another signal of
       the same declared type and dimensions. Each reference has one substitute.
   * - ``pipeline``
     - Adds one cycle of delay to a nonblocking assignment to a whole signal.
       Constant assignments and indexed targets are excluded.
   * - ``sign``
     - Negates the value assigned to a signed variable. Explicit signed
       declarations and types that are signed by default are recognised.
   * - ``array_packed``
     - Reverses a packed declaration range, changing the bit numbering.
   * - ``array_unpacked``
     - Reverses an unpacked declaration range, changing the element order.
   * - ``width``
     - Narrows an internal packed signal by one bit and inserts casts at its
       assignments and references to preserve surrounding expression widths.
       Offered only where every reference can carry a cast, which rules out
       bit selects, port connections and assigned-to concatenations.
   * - ``condition``
     - Forces a branch condition true or false, and changes comparison
       boundaries within the condition. Reset branches are excluded.
   * - ``statement``
     - Replaces a nonblocking assignment in a clocked block with a null
       statement, so the register holds its value. Reset assignments are excluded.
   * - ``operand``
     - Swaps the operands of a non-commutative operator, for example
       ``a - b`` becomes ``b - a``.
   * - ``blocking``
     - Changes a nonblocking assignment to a blocking assignment.
   * - ``nonblocking``
     - Changes a blocking assignment to a nonblocking assignment.

Sites are found from syntax rather than an elaborated design. Elaboration-time
expressions are excluded from operator mutations. Signedness supplied through
a typedef or parameterised type is not resolved. Width mutations are limited to
single internal declarations with literal bounds, at least two bits, no bit or
part selects, and no assignment that reads its own target.

For ``constant``, a sized literal is increased by one, or decreased where the
increased value would not fit its width. An unsized literal is decreased by one,
or changed from zero to one, so that the mutant never exceeds the width of its
context. Literals containing X or Z are not mutated. Literals that define
structure rather than a value are excluded: dimensions, part selects,
parameters, bit selects, replication counts, loop bounds, generate conditions,
delays, system task arguments and case labels.

.. note::

   A mutated reset value is visible only while reset is asserted. A testbench
   that does not check its outputs during reset reports these mutants as
   survivors. The ``constant`` example checks them in its monitor.

For ``case``, each pair of neighbouring items produces one mutant with their
bodies exchanged, and each item produces one mutant with the item removed.
Items with identical bodies are not exchanged. An item is removed only where the
case statement has a default, and only where its body differs from the default.

In ``casez``, ``casex`` and ``case inside``, each wildcard digit of a literal
label produces one mutant with that digit pinned: ``4'b1??0`` becomes
``4'b10?0``. The encodings the item no longer matches take a later item or the
default, so this too requires a default. The digit is pinned to ``0``, or to
``1`` where ``0`` would leave the decode unchanged because an earlier item
already takes the encodings concerned. A digit is skipped where neither value
changes the decode. Labels are never widened, as that can make two items
overlap, and the case keyword and its ``unique`` or ``priority`` qualifier are
never changed. No other label is rewritten.

For ``concat``, a concatenation of *n* elements produces up to *n* - 1 mutants.
A pair of identical elements, or of two zero literals, is skipped. The total
width is unchanged, so the mutant builds for any element widths.

For ``signal``, the substitute is the signal declared nearest to the original
among those declared with the same type, packed and unpacked dimensions and
signedness, the earlier one where two are equally near. ``logic``, ``bit``,
``reg`` and implicit net types are treated as one type. Dimensions are compared
as written, so ``[W-1:0]`` and ``[7:0]`` are different. A reference with no
such signal is not mutated. The following restrictions keep the mutant
buildable:

* Outside an edge-triggered block, the substitute is an input port or a signal
  assigned only in edge-triggered blocks. A combinationally driven signal could
  create a combinational loop.
* Signals named in an event control, such as clocks and resets, are neither
  replaced nor used as substitutes.
* The substitute is never the target of the assignment containing the
  reference.
* Assignment targets and instance port connections are not mutated.
* The substitute is declared before the reference, in the module or in a
  generate block, begin-end block or function that encloses the reference. A
  signal declared inside another scope is not visible and is not used.
* The member in ``s.a`` and the key in ``'{a: x}`` are not signal references
  and are not mutated.

The ``logical_bitwise``, ``bitwise_logical`` and ``typo`` classes model an
operator typed as the one a character away. A logical operator and its bitwise
counterpart give the same result on single-bit operands, so these sites are
filtered to those where the mutation can change the design:

* At least one operand is not known to be a single bit. A comparison, a
  logical expression, a reduction, a ``1'b`` literal, a signal declared without
  a range and a fully indexed vector are recognised as single bits.
* The operands are single bits but the swap changes how the expression groups,
  because ``&`` and ``|`` bind more tightly than ``&&`` and ``||``. For example,
  ``p || q && r`` becomes ``p | q && r``, which is ``(p | q) && r``. The mutated
  expression is parsed again to establish this.

``||`` and ``|`` are not exchanged where the result is only tested for being
non-zero, such as a branch condition or a comparison with zero, because the two
are then equivalent for any operand width.

For ``bitwise_logical`` on a vector, replacing only the operator would change
the width of the expression and the mutant would fail to build. The mutant
instead keeps the original width and computes the value of the logical operator:

.. code-block:: systemverilog

    a & b    ->    $bits(a & b)'(|(a) && |(b))
    ~a       ->    $bits(a)'(!(|(a)))

The report and the ``AVL MUTATION`` comment describe the mutation as
``a & b -> a && b``. Where the swap changes the grouping, the mutant computes
the regrouped expression: ``a & b | c`` becomes
``$bits(a & b | c)'(|(a) && |(b | c))``, because ``a && b | c`` is
``a && (b | c)``.

``!`` and ``~`` on a single-bit operand are exchanged only where the
surrounding expression is wider than one bit, for example ``~en`` assigned to a
vector. There the operand is extended before ``~`` is applied, so the two
operators give different results.

For ``typo``, a right shift is offered only where its left operand is signed and
no unsigned operand in the surrounding expression makes it unsigned. ``<<<`` and
``<<`` are identical, ``==`` and ``===`` differ only for X and Z values, and
replacing ``**`` with ``*`` can change the result width, so these are not mutated.

One operator can belong to more than one class. Requesting ``logical`` and
``logical_bitwise`` together produces two mutants from ``a && b``.

.. note::

   Verilator reports a logical operator applied to a vector, such as
   ``if (a && b)``, as a ``WIDTHTRUNC`` warning. A design written this way needs
   that warning disabled to build under Verilator, for the golden design and the
   mutants alike. The ``logical_bitwise`` example does so in its ``mutation.mk``.

The ``blocking`` and ``nonblocking`` classes require an edge-triggered block
and a later read of the target within the same enclosing block. Their effects
depend on simulation scheduling. When ``condition`` and ``compare`` are both
requested, comparisons used in branch decisions belong to ``condition`` to
avoid duplicate mutations. Using ``compare`` alone still includes them.

Equivalence Checking
--------------------

During generation, yosys compares each mutant with the golden design using a
SAT check over a fixed number of cycles. The default bound is 8 cycles and the
default timeout is 60 seconds per mutant.

.. list-table::
   :header-rows: 1
   :widths: 20 80

   * - Verdict
     - Meaning
   * - ``different``
     - A sequence that distinguishes the designs was found in the formal model.
   * - ``equivalent``
     - No difference was found within the cycle bound and the check's
       zero-initialised state model. This is not an unbounded proof of equivalence.
   * - ``unknown``
     - yosys could not read the design or produce a verdict.
   * - ``timeout``
     - The check exceeded the time limit.
   * - ``skipped``
     - yosys was unavailable or ``--no-equiv`` was specified.

Increase ``--equiv-cycles`` if a defect may take more cycles to become visible.
``--equiv-timeout`` controls the time available for each check. The simulation
regression still runs every mutant, including those marked equivalent. A passing
mutant marked equivalent is excluded from the score; a failing one is counted
as detected. The other verdicts do not exclude a mutant from scoring.

Running a Regression
--------------------

Generation and grading are separate operations. After generating a JSON
catalogue, run the regression with:

.. code-block:: shell

    $ avl-mutation-testing --grade --json mutants/faults.json \
        --make "make sim" --archive mutants

The build must accept ``AVL_MUTANT=0`` to select the golden RTL and a positive
ID to select ``mutants/<id>``. The grader appends this variable to the command
specified by ``--make``. It does not switch sources itself. Use a separate build
directory for each ID, or ensure the build recompiles when the selected RTL
changes. The example makefiles provide this integration.

The golden run must pass before any mutants are scored. For each run, the
grader removes the previous results XML, captures the simulation output and
checks for AVL error, critical or fatal log records, cocotb test failures, or missing
or malformed results XML. These conditions count as detection for a mutant and
as failure for the golden design.

.. note::

   A build failure that produces no results XML also counts as detection.
   Inspect the archived log before treating an unexpected detection as evidence
   that the testbench checked the defect. The process exit status alone is not
   used to determine detection.

The report uses three statuses: ``DETECTED``, ``SURVIVED`` and ``EQUIVALENT``.
The score is calculated as follows:

.. code-block:: text

    score = 100 * detected / (detected + survived)

When there are no scored mutants, the reported score is 100%. Always review the
counts alongside the percentage. A completed regression writes ``summary.json``
beside the catalogue with the mutation, detection, survivor, equivalent and
scored counts, and the score.

With ``--archive mutants``, the golden log is saved as
``mutants/golden/sim.log`` and each mutant log as ``mutants/<id>/sim.log``.
Results XML is copied to the same directory when available. Runs are serial;
the examples share output files such as ``coverage.json`` in the working
directory.

Grading returns exit status 0 when no mutants survive, 1 when there are
survivors, and 2 when the golden run fails. This allows the regression to be
used in CI. For a survivor, inspect the mutation report and simulation log,
check whether the stimulus reaches the changed behaviour, and check whether
the testbench observes the affected result. An unresolved equivalence verdict
may also require investigation before changing the testbench.

Command Line Reference
----------------------

Generation options
~~~~~~~~~~~~~~~~~~

.. list-table::
   :header-rows: 1
   :widths: 30 70

   * - Option
     - Description
   * - ``--source FILE [FILE ...]``
     - SystemVerilog source files. Required for generation and site listing.
   * - ``--output DIRECTORY``
     - Mutant output directory. Default: ``mutants``. Replaced on generation,
       so a directory that the tool did not write itself is refused rather
       than deleted.
   * - ``--types CLASSES``
     - Comma-separated mutation classes. Default: all classes.
   * - ``--count N``
     - Maximum number of mutants. Default: all candidates. Fewer available
       candidates produces a warning rather than a generation failure.
   * - ``--seed N``
     - Seed for random sampling when limiting the candidate count.
   * - ``--json FILE``
     - Write the catalogue to this file. Required later for grading.
   * - ``--html FILE``
     - HTML report location. Default: ``<output>/mutations.html``.
   * - ``--top MODULE``
     - Top module for equivalence checking. Default: the mutated module.
   * - ``--no-equiv``
     - Skip equivalence checking.
   * - ``--equiv-cycles N``
     - Equivalence unrolling bound. Default: ``8``.
   * - ``--equiv-timeout SECONDS``
     - Time limit per equivalence check. Default: ``60``.
   * - ``--list``
     - List selected sites without generating files or checking equivalence.
   * - ``--list-types``
     - List supported classes and exit. No source files are required.

Grading options
~~~~~~~~~~~~~~~

.. list-table::
   :header-rows: 1
   :widths: 30 70

   * - Option
     - Description
   * - ``--grade``
     - Run the golden design and mutants from an existing catalogue.
   * - ``--json FILE``
     - Catalogue to read. Required with ``--grade``.
   * - ``--make COMMAND``
     - Simulation command. Default: ``make sim``.
   * - ``--directory DIRECTORY``
     - Working directory for simulations. Default: the current directory.
   * - ``--results FILE``
     - cocotb results file, relative to the simulation directory.
       Default: ``results.xml``.
   * - ``--var NAME``
     - Make variable used to select the mutant. Default: ``AVL_MUTANT``.
   * - ``--archive DIRECTORY``
     - Save each run's log and results. No archive is written by default.

Relative catalogue and archive paths are resolved from the tool's working
directory, not from ``--directory``. ``--help`` displays all command line options.

API Reference
-------------

The Python functions are documented in
:doc:`avl.tools.mutation_testing </modules/avl.tools.mutation_testing>`.
