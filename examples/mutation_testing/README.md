# Mutation Testing

Mutation testing measures the **testbench**, not the design.

`avl-mutation-testing` injects artificial bugs into the RTL and re-runs the
existing tests against each one. A mutant the tests still pass is a hole in the
verification environment: a class of bug that could ship unnoticed.

## Running everything

From this directory, one campaign per example and a single summary:

```sh
make regression      # every example, then a summary
make -j 6 regression # six examples at a time
make list            # the examples that would be run
make                 # the targets in this directory, and in any one example
make clean
```

```
Mutation testing regression
---------------------------------------------------------------
  alu              PASS  5 mutation(s), score 100.0%
  arith            PASS  2 mutation(s), score 100.0%
  ...
  equivalent       SKIP  needs yosys
  ...
---------------------------------------------------------------
  25/25 passed, 1 skipped
```

`-j` runs that many examples at once. The campaign inside any one of them stays
serial however many jobs are asked for, so each job costs one simulation's worth
of memory. Results are printed as each example finishes, so under `-j` they
arrive in whatever order the examples complete; the summary does not. A failing
example does not stop the others, and one failure anywhere makes the exit status
non zero.

An example passes when the campaign ran, every mutation it asked for was located
and the campaign came back clean — so every mutation was either detected or
proved equivalent. Anything else fails, one failure makes the exit status non
zero, and each run's full log is kept under `.results/<example>.log`. An example
that declares a tool it cannot do without is skipped rather than failed when
that tool is missing, which is how `equivalent` behaves without yosys.

## Running one example

```sh
cd alu          # or any of the others

make sim                   # golden design, exactly like any other AVL example
make sim AVL_MUTANT=2      # build and run mutant 2, which should fail
make mutants               # generate the mutants, check them, write the report
make mutation_regression   # run the testbench against every mutant and score it
make clean
```

Generating the mutants also writes `mutants/mutations.html`, a report explaining
every mutation in its source context, and checks each one against the golden
design with yosys:

```
    1  alu_arith.sv:17   arith    a - b                   ->  a + b
    2  alu_arith.sv:20   arith    a + b                   ->  a - b
    3  alu_logic.sv:17   bitwise  a ^ b                   ->  a & b
    4  example_hdl.sv:69 pipeline valid_out <= valid_in;  ->  valid_out delayed 1 cycle
    5  example_hdl.sv:71 compare  alu_out == '0           ->  alu_out != '0

5 mutation(s)

Equivalence (yosys)
    1  different   differs from the golden design
    2  different   differs from the golden design
    3  different   differs from the golden design
    4  different   differs from the golden design
    5  different   differs from the golden design
```

`make mutation_regression` then runs the testbench against the golden design and
every mutant in turn, and reports what was caught:

```
Mutation regression: 5 mutation(s)

Golden design
  passed

   ID  WHERE             MUTATION                                             STATUS
  ----------------------------------------------------------------------------------
    1  alu_arith.sv:17   a - b -> a + b                                       DETECTED
    2  alu_arith.sv:20   a + b -> a - b                                       DETECTED
    3  alu_logic.sv:17   a ^ b -> a & b                                       DETECTED
    4  example_hdl.sv:69 valid_out <= valid_in; -> valid_out delayed 1 cycle  DETECTED
    5  example_hdl.sv:71 alu_out == '0 -> alu_out != '0                       DETECTED
  ----------------------------------------------------------------------------------
  5 detected, 0 survived
  Score 100.0% (5/5)
```

It exits non-zero if any mutation survives, so it drops into CI like any other
regression. Every run's log and results are kept, so a surprising verdict can be
looked into without re-running the campaign:

```
mutants/golden/sim.log     mutants/golden/results.xml
mutants/1/sim.log          mutants/1/results.xml       mutants/1/*.sv
```

`make mutate` is a shorthand for the same thing. The name `regression` on its own
is already taken by cocotb's makefiles, where it means *run this one test if it
is out of date*.

The campaign within an example is deliberately serial. Every run shares the
example directory and AVL writes `coverage.json` to the working directory under
a fixed name, so running mutants concurrently here would have them overwrite
each other's coverage. Whole examples are a different matter - each has its own
`mutants/` and `sim_build/`, and each runs with its own directory as the working
directory - so `make -j N regression` above runs them side by side.

## How it works

Each mutation is written out as a **complete, standalone copy of the RTL**
carrying exactly one defect:

```
rtl/alu_arith.sv          y = a + b;     the golden source
mutants/2/alu_arith.sv    y = a - b;     mutant 2
```

Six classes are a single swapped operator — `arith`, `bitwise`, `compare`,
`logical`, `shift` and `unary`. Three are an operator written as the one a
character away — `logical_bitwise`, `bitwise_logical` and `typo`, described
under [Typing slips](#typing-slips). The other fourteen rewrite something
larger.

`pipeline` gives a registered signal an extra stage, so the signal arrives a
cycle late.

```
                 y <= result;
        becomes  begin avl_pipe_1 <= result; y <= avl_pipe_1; end
```

with `logic [$bits(y)-1:0] avl_pipe_1 = '0;` declared inside the module. `$bits`
keeps the width from having to be inferred, the initialiser stops the extra
stage pushing an X through the design out of reset, and the `begin`/`end` means
it works whether or not the original statement was already in a block.

Only a whole signal can gain a stage. `mem[wptr] <= wdata` is skipped, because
delaying that would need the index delayed too — a different defect. So is any
assignment from a constant, which is the reset arm of a register and models
nothing anybody would call a pipeline bug.

`sign` negates the value assigned to a **signed** variable:

```
                 diff = a - 1;
        becomes  diff = -(a - 1);
```

Signedness is read from the declarations: an explicit `signed`, or a type that
is signed by default (`int`, `integer`, `byte`, `shortint`, `longint`). An
explicit `unsigned` overrides the default, so `int unsigned` is not a site.
Unsigned variables are never offered — negating one is not a sign error, it is a
wrap, and nobody would have written it that way. Neither is a part select, which
is unsigned in SystemVerilog whatever it was carved out of.

This is read from the file rather than from an elaborated design, so a variable
whose signedness arrives through a typedef or a parameterised type is not
recognised and is simply not offered as a site.

`array_packed` and `array_unpacked` turn a declared dimension around:

```
        logic [W-1:0] a;      becomes  logic [0:W-1] a;      packed
        logic a [0:N-1];      becomes  logic a [N-1:0];      unpacked
```

They are separate classes because they break different things. Reversing a
**packed** dimension renumbers the bits, so it only shows up where the signal is
bit selected — a signal used only as a whole value is unaffected, and the
mutation is equivalent. Reversing an **unpacked** dimension reorders the
elements, so it shows up through assignment patterns and iteration order, not
through plain indexing: `mem[2]` is `mem[2]` either way.

A dimension with nothing to reverse is not offered: `[4]` carries a size rather
than a range, `[0:0]` reversed is itself, and parameter dimensions are left
alone.

`width` takes a bit off a packed declaration, modelling a bus declared one bit
too narrow so its top bit is quietly lost:

```systemverilog
logic [8:0] total;          becomes   logic [7:0] total;
total = a + b;                        total = 8'(a + b);
y     <= total;                       y     <= 9'(total);
```

The casts are not decoration. Narrowing a declaration on its own leaves every
expression the signal takes part in a bit short, and Verilator turns those width
warnings into errors — the mutant would fail to *build*, and a mutant that fails
to build is scored as detected without any testbench having noticed a thing. So
each reference is cast back to the original width and each assignment cast down
to the new one. The widths are then unchanged everywhere except inside the
signal itself, which is exactly the defect.

That rewriting has to reach every reference, so a signal is only offered when it
can all be done safely: internal declarations only (narrowing a port moves the
mismatch to the instantiation, out of reach), literal bounds only (the cast needs
a width), at least two bits wide, one declarator, no bit or part selects, and no
reading of the signal inside an assignment to itself — a counter like
`n <= n + 1` would need the two casts nested, so it is skipped.

A reference also has to be somewhere a cast can go, which rules out two places
that look like reads but are really where the signal is driven: a module port
connection, and an element of a concatenation being assigned to. Casting either
one produces RTL that does not build — Verilator calls `.y(9'(sig))` an
electrical short — and a mutant that does not build scores as detected without a
testbench having noticed anything, which is worse than not offering the site.

Three classes are about control flow rather than what a signal holds.

`condition` works on branch decisions. It holds the branch permanently open and
permanently shut, and it nudges the comparisons the decision is built from:

```systemverilog
if (a > b)   becomes   if (1'b1)   and   if (1'b0)   and   if (a >= b)
```

The first two ask whether the tests go both ways and whether anything checks the
result when they do — line coverage tells you the branch ran, this tells you
whether its consequence is verified. The third asks the sharper question:
whether the stimulus sits on the boundary the branch turns on, since `>` and
`>=` differ only when the operands are equal.

A comparison that forms a branch decision therefore belongs to `condition`
rather than to `compare`, which would otherwise produce the very same mutant.
They are only partitioned when `condition` is actually requested, so `--types
compare` on its own still reaches every comparison in the design.

For a boundary mutation to be worth anything the two arms have to disagree at
the boundary. `if (a > b) pick = a; else pick = b;` is a max(), and a max is the
same whichever way the boundary falls — the equivalence check says so and
rightly excludes it. The example is written so that the arms do disagree.

It also drives `b = a` on every fourth item, and that is not decoration. Taking
one boundary mutation — `a >= b` becoming `a > b`, which differs only when the
operands are equal — and running it across eight seeds:

| | seeds detecting it |
| --- | --- |
| uniform random stimulus | 3 of 8 |
| with `b = a` driven on purpose | 8 of 8 |

Which is what the arithmetic says: `a == b` is expected 200/256 ≈ 0.78 times in
200 uniform byte pairs, so about half of seeds never reach the boundary at all.
Without directed stimulus, whether a boundary mutation is caught is decided by
the seed. That is the whole lesson of the class: the mutations worth having are
the ones your stimulus has to aim at. The reset arm of a clocked block is left alone:
holding that open or shut leaves the reset edge-sensitive but unused, which is a
malformed design rather than a defect, and one the equivalence check cannot read.

`statement` drops a registered assignment, so the register holds instead of
updating — an enable nobody wired up, a write path that never fires. Where
`pipeline` says *late*, this says *never*. The statement becomes a null
statement rather than vanishing, so an `if` without `begin`/`end` around it
still has a statement after it. Clocked blocks only, and not the reset arm.

`operand` turns a non-commutative operator around, keeping the operator and
reversing the meaning:

```systemverilog
a - b   becomes   b - a
a < b   becomes   b < a
```

Commutative operators are excluded — swapping the operands of an add or an and
produces a mutant that cannot differ from the original.

`blocking` and `nonblocking` swap the two kinds of assignment:

```systemverilog
x <= a;   becomes   x = a;      blocking
x = a;    becomes   x <= a;     nonblocking
```

This is the classic race. A blocking assignment in sequential logic hands the
new value to whatever reads it next; a nonblocking one hands over the old one.

Both are only offered where the target is **read again later in the same
begin/end**, because nowhere else can tell the two apart — a nonblocking
assignment nobody reads again behaves exactly like a blocking one, and the
mutation would be dead on arrival. The scope is the enclosing block rather than
the whole always block: a reset arm and the arm beside it are different paths,
and a read over in the other one is never reached from here.

Both are also restricted to edge-triggered blocks. A nonblocking assignment in
combinational logic is a `COMBDLY` error rather than a defect, so the mutant
would fail to build and be scored as detected without a testbench noticing
anything.

One caveat worth knowing: unlike every other class, the effect of these two
depends on simulation scheduling rather than on logic alone, so a mutant could
in principle behave differently under another simulator. Everything here is
checked against Verilator.

### Typing slips

Three classes are the slip of a finger rather than the wrong choice of operator:
one character too many, or one too few.

```systemverilog
a && b    becomes   a & b       logical_bitwise, with || to | and ! to ~
a & b     becomes   a && b      bitwise_logical, with | to || and ~ to !
a >>> 2   becomes   a >> 2      typo, with >> to >>>, ^ to ~^ and ~^ to ^
```

What sets them apart from the operator swaps is that **most of their sites are
no defect at all**. A logical operator and its bitwise twin agree whenever both
operands are a single bit, and in RTL that lints clean that is nearly always.
Offer every `&&` in a design as a site and almost every mutant is equivalent —
no testbench can catch it, and without yosys each one is reported as a hole in
the verification. So a site is only offered where the slip can be seen, which
is one of two places.

**On a vector.** `a && b` asks whether both are non-zero; `a & b` asks whether
they have a bit in common, which `8'h0F` and `8'hF0` do not. `!a` is true only
for zero; `~a` is non-zero for everything but all-ones.

**Through precedence.** `&` binds tighter than `|`, and both bind tighter than
`&&` and `||`. On single bits the operators agree but the grouping does not:

```systemverilog
a[7] || b[7] && a[0]     is   a[7] || (b[7] && a[0])
a[7] |  b[7] && a[0]     is   (a[7] | b[7]) && a[0]      differs: offered
a[7] || b[7] &  a[0]     is   a[7] || (b[7] & a[0])      the same: not offered
```

Whether the operands regroup is not worked out from a precedence table. The
mutated expression is parsed again and the operator's operands are compared
with the ones it had.

One more case is dropped: `a || b` and `a | b` are true for exactly the same
inputs, so wherever the result is only tested for being non-zero — a branch
decision, the operand of another logical operator, a comparison against zero —
that pair is not a site, whatever the widths.

Written the logical way round the slip is a plain splice of the operator.
Written the bitwise way round on a vector it cannot be. `a && b` is one bit
where `a & b` was eight, so every expression it takes part in is suddenly the
wrong width, and Verilator also reports a logical operator on a vector — the
mutant would fail to *build*, and be scored as detected without a testbench
having noticed anything. So, as `width` does, the mutant keeps the widths
around the defect as they were:

```systemverilog
a & b    becomes   $bits(a & b)'(|(a) && |(b))
~a       becomes   $bits(a)'(!(|(a)))
```

The value is what the slip computes — each operand reduced to the truth value
`&&` would have taken of it — and the cast is the zero extension the language
would have applied anyway, spelled out. The report and the marker comment still
name the slip itself, `a & b -> a && b`.

The slip takes its operands as the language would hand them over, not as the
golden expression grouped them. `a && b | c` is `a && (b | c)`, so that is what
the mutant computes, and the cast goes round all of it:

```systemverilog
a & b | c    becomes   $bits(a & b | c)'(|(a) && |(b | c))
```

One bit is not always one bit. An operand is widened to the expression it sits
in before its operator is applied, so assigned to an eight bit `y`, `~en`
inverts all eight bits and `!en` only the one. `!` and `~` on a single bit are
therefore only dropped where nothing around them widens it: in a branch
decision, a concatenation, or beside other single bits on the way to a single
bit target.

A single bit is recognised from the file: a comparison, a logical expression, a
reduction, a `1'b` literal, a signal declared without a range, or a vector with
every dimension indexed. A port that takes its type from the one before it, as
`b` does in `input logic [7:0] a, b`, is read as that type. Anything else — a struct member, a parameter, a
function call — is not known to be a single bit and is offered, leaving the
equivalence check to decide.

`typo` is the rest of the operators that sit a character from a neighbour:

| Slip | Offered |
| --- | --- |
| `>>>` to `>>`, `>>` to `>>>` | Where the left operand is signed, and is still signed once the expression around it has had its say. Nowhere else do the two differ. |
| `^` to `~^`, `~^` to `^` | Everywhere. `^~` is recognised as well. |

The qualification on the shifts matters. In `(s >>> 2) ^ u` the unsigned `u`
makes the whole expression unsigned, `s` included, so the `>>>` is already a
logical shift and swapping it changes nothing. `s >>> 2` assigned on its own, or
standing in a concatenation, keeps its sign and is a site.

Three slips of the same kind are deliberately not offered. `<<<` and `<<` are
the same operator. `==` and `===` differ only on X and Z, which a two-state
simulator and the equivalence check both cannot see. `**` to `*` can change the
width of the result, so the mutant may fail to build rather than misbehave. The
slip between `=` and `<=` is what `blocking` and `nonblocking` are for.

### Constants, case items and concatenations

`constant` gets an integer literal wrong by the least it can be wrong:

```systemverilog
'0        becomes   '1            1'b0      becomes   1'b1
8'd3      becomes   8'd4          cnt + 1   becomes   cnt + 0
```

That is a reset value, a threshold, an increment or a tie-off that is not what
the specification said. A sized literal goes up by one, or down where going up
would not fit in its width. An unsized one goes down by one, or from zero to
one, so the mutant is never a number its context is too narrow for — which
would be a width warning, and a mutant that fails to build. A literal holding
an X or a Z is left alone.

A literal is also left alone wherever changing it changes the structure of the
design rather than a value in it: a dimension, a part select, a parameter, a
bit select, a replication count, a loop bound, a generate condition, a delay,
an argument of a system task. A case label is left to `case`.

Reset values are sites, on purpose. They are the constants a testbench is
least likely to look at, and the `constant` example shows it: two of its four
mutations change what a register resets to, and both survive until the monitor
checks the outputs while reset is asserted.

`case` works on the items of a case statement:

```systemverilog
2'd0: y = a;                2'd0: y = b;
2'd1: y = b;     becomes    2'd1: y = a;         two neighbours swapped

2'd1: y = b;     becomes                         dropped, so that 2'd1
default: y = '0;            default: y = '0;     takes the default
```

That is a decoder or a state machine with two entries crossed, or with one
missing. `condition` only reaches `if` and `?:`, so without this class a design
whose control is all case statements has nothing mutated in it.

Each pair of neighbouring items gives one swap, and each item one drop. Two
items with the same body are not swapped, an item that already does what the
default does is not dropped, and nothing is dropped from a case with no
default: there the mutant would be a latch or an unassigned variable rather
than a wrong decode. Labels are never exchanged — swapping two bodies is the
same defect as swapping two labels, and cannot produce a duplicate.

A label with wildcards is narrowed, in `casez`, `casex` and `case inside`:

```systemverilog
4'b1??0: y = b;     becomes    4'b10?0: y = b;     one wildcard digit pinned
```

That is a decode that matches less than it should, and only stimulus that
reaches the encodings left out can show it. Each wildcard digit of a literal
label gives one mutation, again only where there is a default to catch what
the item gives up. The digit is pinned to `0`, or to `1` where an earlier item
already takes the encodings `0` would give up — in a priority decode of
`4'b???1` then `4'b??1?`, the last digit of the second label can be pinned to
neither and is not a site. A label is never widened, which can make two items
overlap, and `case`, `casez`, `casex`, `unique` and `priority` are never
exchanged for one another: those mutants are equivalent, are rejected by lint,
or change only a simulation check that a scoreboard cannot see.

`concat` swaps two neighbouring elements of a concatenation:

```systemverilog
{hi, lo}   becomes   {lo, hi}
```

A field, a byte or a padding bit on the wrong side. The width of the whole is
unchanged, so the mutant builds whatever the widths of the two. A
concatenation of n elements gives n − 1 mutations; a pair that is the same
thing twice, or two zeros, is skipped. A concatenation on the left of an
assignment is a site like any other.

### The wrong signal

`signal` reads one signal where another was meant:

```systemverilog
y <= a_data;   becomes   y <= b_data;
```

This is the copy and paste bug — a block duplicated for a second channel with
one name left unchanged — and no operator swap reaches it.

Swapping every reference for every other signal would be far more mutants than
anybody wants, so each reference gets **exactly one substitute**: the signal
declared with the same type and dimensions that is declared nearest to it, the
earlier of two equally near. Nearest because that is the one a person would
have confused it with; `a_data` and `b_data` sit side by side. `logic`, `bit`,
`reg` and a bare range are one family, so a `wire [7:0]` can stand in for a
`logic [7:0]`; anything else — a struct, a typedef, an `int` — is only like
another signal declared with the very same type. A reference with nothing like
it has no substitute and is not a site.

The mutant has to remain a design that builds, which limits what the substitute
may be:

| Where the signal is read | What may be read instead |
| --- | --- |
| In a clocked block | Any signal like it |
| Anywhere else | An input port, or a register. Never something driven by logic: reading that where it was not read before can close a combinational loop, which a simulator refuses. |

The substitute also has to be visible where it is read: declared above the
reference, in the module or in a generate block, a begin-end block or a
function the reference sits inside. A signal declared within some other
generate block is out of reach. And the `a` of `s.a` or of `'{a: x}` names a
struct member, not the module's signal `a`, so it is not a site.

Clocks and resets are neither swapped nor swapped in — a register clocked or
reset by a data signal is a malformed design, not a wrong one. A signal is not
swapped for the target of the assignment it is read in, which would be a
register holding and is what `statement` is for. And a reference that is driven
rather than read is not a site: an assignment target, or a port connection,
since which of an instance's ports are outputs cannot be told from one file.

Shapes are read from the file, as everywhere else here. Two signals declared
`logic [W-1:0]` are alike; one declared `logic [W-1:0]` and one `logic [7:0]`
are not, whatever `W` is.

### More than one defect

One declaration can carry more than one defect. `logic [7:0] lut [0:3]` has a
packed dimension and an unpacked one, and they are separate mutants.

One operator can too. `a && b` is a site for `logical`, which makes it `||`, and
for `logical_bitwise`, which makes it `&`, and since those are different bugs
asking for both classes generates both.

One statement can too. A nonblocking assignment to a signed register is a
candidate for both `sign` and `pipeline`, and since those are different bugs
both are generated, as separate mutants.

Nothing in the testbench knows that mutation testing is happening. A mutant is
ordinary RTL that happens to be wrong, so it builds and runs like any other
design on any simulator.

Every line a mutation changed carries a marker saying what was done to it:

```systemverilog
alu_out = a - b;  /* AVL MUTATION - arith: a + b -> a - b */
```

A mutant is otherwise indistinguishable from the golden source, and one will
sooner or later turn up in an editor, a debugger or a waveform with no
indication of which it is. The marker is that indication. Where a mutation
changes more than one line - `pipeline` rewrites a statement and declares a
register above it - every line it touched is marked.

Mutation sites are found with [pyslang](https://pypi.org/project/pyslang/),
whose concrete syntax tree round trips back to the original source byte for
byte. The parser only locates the exact source span of each operator; the
rewrite is a splice over that span, so formatting and comments survive.

Elaboration time constants are skipped. Mutating the `WIDTH-1` of a port or the
`AW-1:0` of a part select is a structural change or a compile error, not a
design bug, so those are not offered as sites.

## Designs of more than one file

The ALU is split across three files, and the mutations land in whichever one
holds the site:

```
rtl/alu_arith.sv    the add and the subtract        arith
rtl/alu_logic.sv    the and and the xor             bitwise
rtl/example_hdl.sv  the zero flag comparison        compare
                    a cycle of delay on an output   pipeline
```

Nothing special is needed. `GOLDEN_RTL` defaults to every `.sv` under `rtl/`,
sorted so the mutations are numbered identically on every machine, and each
mutant is a **complete copy of all three files with one of them changed**:

```
mutants/2/alu_arith.sv     <- the mutated file
mutants/2/alu_logic.sv     <- byte for byte the golden source
mutants/2/example_hdl.sv   <- byte for byte the golden source
```

That is why the build never has to know which file a mutation landed in. It
compiles `mutants/<id>/*.sv` and gets one defect wherever it happens to be.

The one thing a hierarchical design does need is `--top`. Without it the
equivalence check is pointed at whichever module the mutation landed in, so a
mutation in `alu_arith` would be compared against `alu_arith` in isolation
rather than against the whole design — and a sub-module difference the top masks
would be reported as `different` when nothing could ever detect it. The
`sim.mk` passes `--top $(TOPLEVEL)`.

To run the generator over several files by hand, just list them:

```sh
avl-mutation-testing --source rtl/*.sv --top example_hdl \
                     --types arith,bitwise --count 4 --list
```

## One seed for the campaign

Every AVL example pins the seed, in `examples/sim.mk`:

```make
COCOTB_RANDOM_SEED   ?= 1
export COCOTB_RANDOM_SEED
```

A campaign leans on that harder than most examples do. Without it cocotb draws a
fresh seed from the clock for each simulation, so the golden design and every
mutant see different stimulus. A campaign run that way
can report a mutation as detected and the next run report the same mutation as a
survivor, with nothing changed in the design or the testbench — and a survivor is
exactly the result you would act on, by going to look for a verification hole
that the previous run said was not there.

Pinning the seed does not make boundary mutations reliably caught; it makes the
answer stable, so that a survivor means something. Catching them reliably is
what directed stimulus is for. Override the seed to sweep, but sweep the whole
campaign together.

## Equivalence checking

A mutation that does not change what the design does can never be caught by any
testbench. Report it as a survivor and you have invented a verification hole
that is not there. This is the standard nuisance of mutation testing, and it is
why the score is meaningless without some way of spotting them.

If [yosys](https://yosyshq.net/yosys/) is on `PATH`, generation builds a miter
of the golden design against each mutant and asks a SAT solver to break it:

| Verdict | Meaning |
| --- | --- |
| `different` | An input sequence exists that tells the mutant apart. A testbench that exercises this logic can catch it. |
| `equivalent` | No such sequence within the unrolling bound. Reported separately by the regression and excluded from the score. |
| `unknown` | yosys could not read the design or could not decide. |
| `timeout` | The solver ran out of time. |
| `skipped` | yosys is not installed, or `--no-equiv` was passed. |

Only `different` is a sound proof. `equivalent` means *no difference within
`--equiv-cycles` cycles* (8 by default), not a proof of equivalence — a mutation
that takes longer than that to show will be labelled `equivalent`. Raise the
bound if you suspect that; `--equiv-timeout` caps the solver per mutation.

None of this is required. Without yosys the flow works exactly as before, and
every mutation is marked `skipped`.

The `equivalent` example is a negative test for all of this. Its RTL adds zero:

```systemverilog
pass_through = a + 8'd0;
```

The `arith` mutation turns that into a subtract — a change to the source that is
no change at all to the design. Beside it sits an ordinary xor mutation that
should be caught, so one campaign shows both outcomes:

```
    1  example_hdl.sv:29 a + 8'd0 -> a - 8'd0                  EQUIVALENT
    2  example_hdl.sv:39 pass_through ^ b -> pass_through & b  DETECTED
  1 detected, 0 survived, 1 equivalent (not scored)
  Score 100.0% (1/1)
```

Run the same campaign with `--no-equiv` and the first mutation is reported as a
survivor instead, the score drops to 50%, and the run fails — telling you that
you have a hole in the testbench when you have nothing of the kind. That is the
whole argument for the equivalence check, and the example exists so the claim is
tested rather than asserted.

It is the one example that needs yosys, so it declares that in its
`mutation.mk`:

```make
MUTATION_REQUIRES := yosys
```

The regression skips an example whose required tools are missing rather than
failing it, and reports the skip in the summary.

## Choosing the mutations

Each example sets its own mutations in `mutation.mk`:

```make
MUTATION_TYPES := arith,compare
MUTATION_COUNT := 3
```

`avl-mutation-testing --list-types` lists the available classes: `arith`,
`bitwise`, `compare`, `logical`, `shift`, `unary`, `pipeline`, `sign`,
`array_packed`, `array_unpacked`, `width`, `condition`, `statement`, `operand`,
`blocking`, `nonblocking`, `logical_bitwise`, `bitwise_logical`, `typo`,
`constant`, `case`, `concat` and `signal`. To see the sites without generating
anything:

```sh
avl-mutation-testing --source rtl/example_hdl.sv --types arith --list
```

When there are more sites than `--count`, variety comes before repetition. Every
class is represented before any class appears twice, and within a class every
operator is used before any operator is used twice — so asking for four
mutations of a file full of adds gets you an add, a comparison and a shift
before it gets you a second add. Classes are offered in the order you list them
in `--types`, which decides what to drop when `--count` is smaller than the
number of classes, and sites are taken in source order within an operator, so
the result is fully determined.

Defects of one sort tend to cluster — a file will have a run of adds long before
its first comparison — so taking sites in source order would spend the whole
budget on one class and never reach the rest.

Add `--seed` to sample randomly instead, reproducibly.

## The examples

Twenty-three of them are synthetic, one per mutation class. Each is a tiny DUT
holding sites of that class and nothing else, with a testbench small enough to
read in one sitting, so a class can be seen on its own:

| Example | RTL | Mutations |
| --- | --- | --- |
| `arith` | `y <= (a + b) - 9'd1` | the add, the subtract |
| `bitwise` | `y <= (a & b) ^ (a \| b)` | the and, the or, the xor |
| `compare` | `y <= {(a < b), (a == b)}` | the less-than, the equality |
| `logical` | `y <= {a>0 && b>0, a>0 \|\| b>0}` | the and, the or |
| `shift` | `y <= (a << 1) \| (b >> 1)` | the left shift, the right shift |
| `unary` | `y <= ~a` | the `~`, and the `!` of the reset |
| `pipeline` | `y <= a ^ b` | a cycle of delay on `y`, and on `valid_out` |
| `sign` | signed `sum = a + b; y <= sum` | both signed assignments |
| `operand` | `y <= {(a < b), (a - b)}` | both non-commutative operators reversed |
| `statement` | `valid_out <= valid_in; y <= {1'b0, a ^ b}` | either registered assignment dropped, so its register holds |
| `blocking` | two-stage `valid_d`/`data_d` pipeline | both `<=` made blocking, where the target is read again below |
| `nonblocking` | `sum = a + b; dif = a - b` in a clocked block | both `=` made nonblocking |
| `array_packed` | `rev[i] = a[7-i] ^ b[i]` over `logic [7:0]` | the four packed ranges — `a`, `b`, `y`, `rev` — turned around |
| `array_unpacked` | `logic [7:0] lut [0:3]` | the unpacked range turned around, reordering the entries |
| `width` | `logic [8:0] total = a + b` | `total` narrowed to `[7:0]`, losing the carry |
| `condition` | six comparisons, three as `if` predicates and three as `?:` | each held open, held shut, and nudged to its neighbouring comparison — 18 in all |
| `logical_bitwise` | `if (a && b)`, `if (!b)`, `a[7] \|\| b[7] && a[0]` | the `&&` and the `!` on vectors, and the `\|\|` that regroups as `\|` |
| `bitwise_logical` | `a[7] & b[7] \| a[0]`, `(a & b) \| ~a` | the `&` that regroups as `&&`, and the `&`, `\|` and `~` on vectors |
| `typo` | signed `level >>> 2` and `trend >> 1`, `a[0] ~^ b[0]`, `drop ^ fold` | each right shift made the other, the xnor made an xor and the xor an xnor |
| `constant` | reset to `1'b0` and `'0`, then `y <= {1'b0, a} + 9'd3` | both reset values, the padding bit and the offset, each wrong by one |
| `case` | `unique case (a[1:0])` of three items and a default, and `unique casez (a[7:4])` with the label `4'b1?0?` | the two pairs of neighbours swapped, each of the four items dropped, and each of the two wildcard digits pinned |
| `concat` | `y <= {1'b0, a[3:0], b[3:0]}` | the padding bit swapped with the nibble beside it, and the two nibbles with each other |
| `signal` | `lo = a & b; hi = a \| b; y <= hi - lo` | each read of `a` made `b` and of `b` made `a`, and `hi` and `lo` likewise |

All twenty-three share one interface — `clk`, `rst_n`, `valid_in`, `a`, `b` in and
`valid_out`, `y` out — so the testbenches are identical apart from the reference
`model()`, and any one of them reads against the others.

Five need something shaped for the class, which is the point of those classes:

* `compare` — `<` and `<=` differ **only** when `a == b`. Uniform random bytes
  hit that less than once in 200 items on average, so the mutant would survive
  more often than not. The sequence forces `b = a` on every fourth item.
* `logical` — `&&` and `||` agree unless the two conditions disagree, which
  needs an operand to be zero. The sequence forces `a = 0` or `b = 0` on half
  the items.
* `condition` — holding a branch constant shows on any input, but nudging `>`
  to `>=` needs the same `a == b` boundary that `compare` does, so the sequence
  lands on it rather than waiting to stumble across it.
* `blocking` — a valid path that is high every cycle cannot show a defect that
  slides `valid_out` by one, so the sequence leaves an idle cycle between items.

* `constant` — needs a check rather than stimulus. Two of its mutations are
  reset values, which no item passing through the scoreboard can expose, so
  the monitor looks at `valid_out` and `y` while reset is asserted. Take that
  check out and both survive.

The other eighteen are exposed by uniform random stimulus. All twenty-three score
100%, and yosys proves every one of their mutations differs from its golden
design.

`logical_bitwise` and `bitwise_logical` each hold one site that is **not**
offered, on purpose: the `&&` of `a[7] || b[7] && a[0]` and the `|` of
`a[7] & b[7] | a[0]`. Both are on single bits and neither regroups, so the slip
changes nothing. `--list` shows three and four sites, not four and five.

`logical_bitwise` is the one example that turns a simulator warning off, in its
`mutation.mk`:

```make
COMPILE_ARGS += -Wno-WIDTHTRUNC
```

Its RTL tests vectors for being non-zero with `&&` and `!`, which is exactly
where the slip does its damage and which every simulator accepts. Verilator
alone reports a logical operator on a vector as a width warning and stops on
warnings, so that one is waived, for the golden design and the mutants alike.

The remaining three examples are less synthetic:

| Example | Design | `--types` | Mutations |
| --- | --- | --- | --- |
| `equivalent` | `pass_through = a + 8'd0`, then `y <= pass_through ^ b` | `arith,bitwise` | the add of zero, which no input can expose, and the xor, which any can |
| `alu` | Registered 8 bit ALU, three files | `arith,compare,bitwise,pipeline` | the add and subtract in `alu_arith`, the xor in `alu_logic`, the zero flag comparison and a cycle of delay on `valid_out` in the top |
| `fifo` | Synchronous FIFO | `arith,pipeline` | the occupancy subtract, the two pointer increments, a cycle of delay on both pointers |

`equivalent` is the one example that needs yosys, and the regression skips it
when yosys is missing rather than failing it. Its RTL adds zero, so flipping
that `+` to a `-` changes nothing a testbench could ever see. Scoring it as a
survivor would report a verification hole that is not there; the equivalence
check proves it is no change at all and leaves it out of the score, which is
what makes the claim below about the other two worth anything.

`alu` and `fifo` both score 100%, and yosys proves every mutation differs from
its golden design, so those are real detections rather than mutants that could
not have failed.

That is the uninteresting answer, and it is worth breaking one to see the
interesting one. Delete this line from the ALU model in `alu/cocotb/example.py`:

```python
model_item.zero.value = int(out == 0)
```

The score drops to 4/5 and mutation 5 survives, because nothing in the testbench
looks at the zero flag any more. Yosys still calls that mutation `different`,
which is what tells you it is a genuine hole rather than an equivalent mutant.

## Detection

AVL logs an error and keeps going rather than aborting the test, so a
scoreboard mismatch is an `ERROR` record and not a cocotb failure. A mutant
counts as detected if the run logged an error, if cocotb recorded a failure, or
if the simulation did not complete.

This is why the golden run is checked first. If the testbench cannot pass the
unmutated design, every mutant would score as detected and the result would be
meaningless, so the regression stops there.
