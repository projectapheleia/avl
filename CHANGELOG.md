# Changelog

## [v1.4.0] - 2026-12-14

### Added
 - AVL and SystemVerilog UVM components can share one testbench, through the packaged `avl_uvm` module: instantiate it at the top level and `Component.start()` keeps the AVL phases in step with the UVM common phases and fails the cocotb test if UVM reported an error. The UVM common phases AVL lacks are added; `avl.Uvm.enable()` points AVL at an instance elsewhere in the hierarchy. `avl-get-verilog` prints the module's path. Tested with Verilator 5.048 and Accellera UVM 2020-3.1. See the [guide](doc/source/uvm/uvm.rst) for setup and limitations, and [examples/uvm](examples/uvm) for examples, which need `UVM_HOME`.
 - Floating point formats for machine learning: `avl.BFloat16` (`avl.BF16`); FP8 `avl.Fp8E4M3FN`, `Fp8E5M2`, `Fp8E4M3`, `Fp8E3M4`, `Fp8E4M3FNUZ`, `Fp8E5M2FNUZ`, `Fp8E4M3B11FNUZ` and the unsigned `Fp8E5M3FNU`; the OCP MX block scale `Fp8E8M0FNU`; FP6 `Fp6E2M3FN` and `Fp6E3M2FN`; and FP4 `Fp4E2M1FN`. Values, rounding and arithmetic are those of [ml_dtypes](https://github.com/jax-ml/ml_dtypes), now a dependency, which adds these formats to numpy as numpy types; AVL does no floating point arithmetic of its own. `to_bits()` and `from_bits()` give the encoding in the low `width` bits. All can be randomized under constraints. Z3 has no sort for most of these formats, since their special values, bias or sign differ from IEEE 754, so each is solved in a native Z3 sort with the same precision and two more exponent bits. Constraints read from ml_dtypes allow only the format's own values, and ml_dtypes then casts the solution without changing it. A constraint means what the same expression means in Python: a constant is rounded to the format by ml_dtypes, and `+`, `-`, `*`, `/` are done in float32 and rounded to the format as ml_dtypes does it, with the rounding steps taken from ml_dtypes; comparisons follow IEEE 754. A constraint that only compares solves in 2 to 4 ms, about the same as `avl.Fp16`; one with arithmetic costs two to five times the same constraint on `avl.Fp32`. Examples under `examples/variables/ml_float` and `examples/constraints/ml_float`.

### Changed
 - Floating point types read their width, largest value and Z3 sort from `ml_dtypes.finfo` of their numpy or ml_dtypes type, on first use, rather than from constants entered by hand. A floating point class is defined by naming its type in `_value_dtype_`. Values are unchanged.
 - Documentation: the variable types table had `avl.Half` and `avl.Float` the wrong way round: `shortreal` is `avl.Float` / `avl.Fp32`, and half precision, which has no SystemVerilog type, is `avl.Half` / `avl.Fp16`.

### Fixed
 - Object(): a constrained floating point variable could be given the bit pattern of its solution read as a number. The variable shares its Z3 name with the bit vector randomization draws over, and when the solver listed the bit vector after the float, its value was taken as an integer and cast. `avl.Fp16`, `Fp32` and `Fp64` were not seen to be affected, but nothing guaranteed the order. The bit vector is now read as a bit pattern, the same as the float.

## [v1.3.0] - 2026-12-12

### Added
 - Mutation testing: three classes for an operator typed as the one a character away. `logical_bitwise` writes `&&`, `||` and `!` as `&`, `|` and `~`; `bitwise_logical` is the same slip the other way; `typo` swaps `>>>` with `>>` and `^` with `~^`. A logical operator and its bitwise twin agree on single bits, so most such sites are no defect at all and would only be reported as verification holes that are not there. A site is therefore offered only where the slip can change the design: on a vector, where `a && b` and `a & b` ask different questions, or on single bits where the swap regroups the expression, since `&` and `|` bind tighter than `&&` and `||` - `p || q && r` becomes `(p | q) && r`. Regrouping is established by parsing the mutated expression again rather than from a precedence table. `||` and `|` are not exchanged where the result is only tested for being non-zero, where the two are equivalent whatever the widths. Written the bitwise way round on a vector the mutant keeps the width the expression had, `a & b` becoming `$bits(a & b)'(|(a) && |(b))`, so that it still compiles without width warnings and is not scored as detected for failing to build; where the swap regroups, the cast goes round the regrouped expression, `a & b | c` becoming `$bits(a & b | c)'(|(a) && |(b | c))`. `!` and `~` on a single bit are exchanged only where the expression around them is wider than one bit, since the operand is extended before `~` is applied. A right shift is offered only where its left operand is signed and nothing in the expression around it makes it unsigned, the one place `>>>` and `>>` differ. `<<<` for `<<`, `===` for `==` and `*` for `**` are not offered: the first two cannot be told apart by a two-state simulator, and the third can change the width of the result, so that the mutant fails to build. One operator can now belong to more than one class, so asking for `logical` and `logical_bitwise` together gives two mutants from `a && b`. Three examples under `examples/mutation_testing`, one per class - `logical_bitwise`, `bitwise_logical` and `typo` - bringing the total to twenty-two.

 - Mutation testing: three classes for defects no operator swap reaches. `constant` gets an integer literal wrong by one - `'0` to `'1`, `1'b0` to `1'b1`, `8'd3` to `8'd4` - so a reset value, a threshold, an increment or a tie-off that is not what was specified; a sized literal goes up, or down where up would not fit, and an unsized one goes down, or from zero to one, so that the mutant is never too wide for its context. Literals that are structure rather than value are left alone: dimensions, part selects, parameters, bit selects, replication counts, loop bounds, generate conditions, delays, system task arguments and case labels. `case` exchanges the bodies of two neighbouring case items, and drops an item so that its label takes the default, which is only done where the case has one; `condition` reaches `if` and `?:` only, so a design whose control is all case statements previously had nothing mutated in it. `concat` exchanges two neighbouring elements of a concatenation, leaving the width of the whole unchanged. Three examples under `examples/mutation_testing`, one per class, bringing the total to twenty-five; the `constant` example's monitor checks the outputs while reset is asserted, without which its two reset value mutations survive.

 - Mutation testing: the `case` class narrows wildcard labels. In `casez`, `casex` and `case inside`, each wildcard digit of a literal label gives one mutant with that digit pinned, `4'b1??0` becoming `4'b10?0`, so the item matches fewer encodings than it should and the rest take a later item or the default. Only a case with a default is narrowed. The digit is pinned to `0`, or to `1` where an earlier item already takes the encodings `0` would give up, and is skipped where neither value changes the decode. Labels are not widened, and the case keyword and `unique`/`priority` are not changed: those mutants are equivalent, fail lint, or cannot be seen by a testbench that checks outputs. The `case` example gains a `casez` decode and goes from five mutations to eight.
 - Mutation testing: a `signal` class, for the copy and paste bug of one signal read where another was meant, `y <= a_data` becoming `y <= b_data`. Each reference gets exactly one substitute rather than one per other signal: the signal declared with the same type, dimensions and signedness that is declared nearest to it. So that the mutant still builds, the substitute outside a clocked block is only ever an input port or a register, never a signal driven by logic, which could close a combinational loop; clocks and resets are neither swapped nor swapped in; a signal is not swapped for the target of the assignment it is read in; assignment targets and instance port connections are not sites; the substitute is declared above the reference in a scope that encloses it, so a signal local to another generate block is never used; and a struct member or assignment pattern key that shares a signal's name is not a site. A `signal` example under `examples/mutation_testing` brings the total to twenty-six.
 - `avl.VcdDriver`: replay VCD captures onto the DUT at their recorded times or cycle by cycle on a testbench clock. Supports individual signal and scope bindings, output exclusions, replay windows, and run phase objections. Timed and clocked examples under `examples/vcd_driver` replay a capture of a hundred additions and check the results against a model.
 - `avl.Vcd`: read VCD signals, aliases and value changes, find signals with `lookup()`, list signals with `scope()`, look up values at a timestamp, find clock edges, and merge signal timelines.
 - [#103](https://github.com/projectapheleia/avl/pull/103) `avl.Memory` is now an `avl.Object`, so the factory can override it by type. `Memory(width)` callers are unchanged; name and parent are optional. `Memory.compare()` compares two memories byte by byte, reading untouched bytes through `init_fn` without storing them. Example under `examples/memory/override`.

### Fixed
 - Mutation testing: the `sign` class, and so any run with the default `--types`, stopped with `AttributeError: 'Token' object has no attribute 'name'` on a file declaring more than one signed variable in a single declaration, such as `logic signed [3:0] p, q;`. The commas between the declarators were being read as declarators.
 - Mutation testing: an operator inside a macro expansion was offered as a site by the operator classes, with offsets that index the macro's text rather than the file, so the mutant was spliced into whatever the file held at that position - in the worst case the `` `define `` itself. Such operators are no longer sites.
 - Covergroup(): `get_bins()` returned `(covered, total)` where its documentation, and `Coverpoint.get_bins()`, give `(total, covered)`. The two counts from each coverpoint were unpacked the wrong way round before being summed. `get_coverage()` read them in the documented order, so it divided total by covered - over 100% for a partly covered group. Both now agree with the documentation.
 - Coverage(): `coverage.json` was not written unless the testbench had built a coverage report of its own before exit. Since v1.1.0 pandas is loaded on first use, and for such a testbench first use was the exit handler - by which point the interpreter is shutting down and the import fails with `can't register atexit after shutdown`. pandas is now loaded when the first covergroup is created, so a testbench without coverage still does not pay for it.
 - Memory(): importing a `vhex` file dropped the first two digits of any line whose data began with the hex digits `0b`, as the `0b` radix prefix was stripped whatever the format. Only the prefix belonging to the format is removed now - `0x` for `vhex`, `0b` for `vbin` - in either case, and tabs between digits are ignored as spaces already were.
 - [#102](https://github.com/projectapheleia/avl/pull/102) The two ruff findings in v1.2.0: `zip()` in `Log._format_headings` takes `strict=True` (B905), and the imports of `examples/logging/repeated_headers_yaml` are sorted (I001).

### Changed
 - README and documentation: added [avl-ethernet](https://github.com/projectapheleia/avl-ethernet) (Ethernet UVC) to the Additional Libraries / UVCs lists.
 - README and documentation: added [avl-lpddr](https://github.com/projectapheleia/avl-lpddr) (LPDDR UVC) to the Additional Libraries / UVCs lists.
 - README and documentation: added an Industry Support section to the README and the documentation front page, carrying the Cadence logo and Cadence's statement of support for AVL with its verification tools.

## [v1.2.0] - 2026-09-19

### Added
 - Mutation testing: `avl-mutation-testing` generates mutated copies of the RTL from a golden source and grades the testbench on how many it catches. Sites are located with [pyslang](https://pypi.org/project/pyslang/); the number and classes of mutation are set with `--count` and `--types` (`arith`, `bitwise`, `compare`, `logical`, `shift`, `unary`, `pipeline`, `sign`, `array_packed`, `array_unpacked`, `width`, `condition`, `statement`, `operand`, `blocking` and `nonblocking` - the last ten giving a registered signal an extra cycle of delay, negating the value assigned to a signed variable, turning a declared packed or unpacked dimension around, taking a bit off a packed declaration with the references cast so that the mutant still compiles without width warnings, holding a branch permanently open and permanently shut and nudging the comparisons it is built from, dropping a registered assignment so its register holds, turning a non-commutative operator's operands around, and swapping blocking for nonblocking assignment and back where the target is read again in the same block). Every line a mutation changes carries a `/* AVL MUTATION - <what was done> */` comment, so a mutant that turns up in an editor, a debugger or a waveform cannot be mistaken for the golden source. Generation writes `mutations.html`, a report explaining each mutation in its source context. Where [yosys](https://yosyshq.net/yosys/) is installed each mutation is also proved to change the design, so a mutant that no testbench could ever catch is reported as equivalent rather than counted as a verification hole. The campaign leans on the pinned `COCOTB_RANDOM_SEED` below so that the golden design and every mutant see the same stimulus; without it cocotb draws a fresh seed per simulation and a mutation's fate depends on which random numbers its own run happened to draw. `make mutation_regression` runs the testbench against the golden design and every mutant, reports what was caught, keeps each run's log and results, and exits non-zero if any mutation survives. Nineteen examples under `examples/mutation_testing`: sixteen synthetic ones, one per mutation class, each a small DUT holding sites of that class alone with a testbench that detects them, an `equivalent` example whose RTL adds zero, so that one mutation is provably no change at all and the equivalence check is tested rather than assumed, plus a registered ALU split across three files and two sub-modules showing mutation of a hierarchical design, and a single file synchronous FIFO. `make regression` in `examples/mutation_testing` runs every campaign and reports one summary, failing with a non-zero exit status if any example did not run, did not locate every mutation it asked for, or left a mutation undetected; an example that declares a tool it cannot do without, as `equivalent` declares yosys, is skipped rather than failed when that tool is missing. The regression takes `-j`, running that many examples at once - each example has its own working directory, `mutants/` and `sim_build/` - while the campaign inside any one example stays serial, since its mutants share a directory and AVL writes `coverage.json` to the working directory under a fixed name.

### Changed
 - Mutation generation: when there are more candidate sites than `--count`, every class is now represented before any class repeats, and every operator within a class before any operator repeats. Previously the first N in source order were taken, which could spend the whole budget on one class. Classes are prioritised in the order given to `--types`.
 - `avl.sh`: warns when Yosys is not on PATH, in the same way it already does for Graphviz, since without it the mutation testing equivalence stage is skipped.
 - `examples/sim.mk`: every example now pins `COCOTB_RANDOM_SEED ?= 1`, so a run is the same run every time. Previously cocotb drew a fresh seed from the clock per simulation, and an example whose stimulus only occasionally reaches a corner passed or failed on the draw - `sequences/sequence_of_sequences` failed roughly one run in four. Override it to sweep, for one example or for a whole regression: `make sim COCOTB_RANDOM_SEED=42`.
 - `examples/sim.mk`: the RTL to compile is now `AVL_RTL`, defaulting to `$(CURDIR)/rtl/example_hdl.sv` as before, so an example can build a generated copy of its RTL without departing from the standard flow.
 - README and documentation: added [avl-jtag](https://github.com/projectapheleia/avl-jtag) (JTAG UVC) and [avl-spi](https://github.com/projectapheleia/avl-spi) (SPI UVC) to the Additional Libraries / UVCs lists.
 - [#100](https://github.com/projectapheleia/avl/pull/100) Documentation: the Z3 chapter's link to the Z3 Python API pointed at a page that no longer exists, and a couple of typos alongside it.

## [v1.1.1] - 2026-09-12

### Fixed
 - [#95](https://github.com/projectapheleia/avl/issues/95) Log(): the final buffer was written twice. Both shutdown paths flush - the cocotb test summary and an atexit handler - and flushing did not drain the buffer, so whatever was still held at the first was appended again by the second. Flushing now drains it, outside the log file check so that the buffer stays bounded by the flush level even when no log file is set.
 - [#97](https://github.com/projectapheleia/avl/issues/97) Log(): txt, md and rst repeated the table header on every flush. Only the first chunk is headed now. In markdown the repeat was more than cosmetic - a second header and separator row ended the table, so every record after it stopped being a row. csv, json and yaml were already correct.

### Changed
 - Log(): txt, md and rst now use fixed column widths (`_COLUMN_WIDTHS_`), so the chunks written by successive flushes line up as one continuous table instead of each being sized to its own content. Values wider than their column are wrapped.

## [v1.1.0] - 2026-09-06

### Added
 - benchmarks/: a benchmark suite covering the four things a testbench spends its time on - start-up, object and variable creation, randomization and logging. Each records runs with `--json`/`--label` and compares against them with `--compare`, and `make` targets in `benchmarks/` list, run and clean the lot. `benchmarks/examples` additionally times every example against the released `avl-core` of the same version, to show what a local change is worth on real testbenches rather than on microbenchmarks. Results and write-ups are in each benchmark's `results/` directory, and summarised in the Benchmarks chapter of the documentation.
 - benchmarks/comparison: measures AVL against the alternatives rather than against itself. The same workload - sixteen classes, each declaring four unsigned logic vectors and two signed integers under eleven arithmetic, bitwise and related constraints, and each written with different constants - is written out in SystemVerilog, in AVL and in pyvsc, and run four ways: by the simulator's own constraint solver, from the `run_phase` of a pyuvm test, against the latest released `avl-core` from PyPI, and against the AVL in the working copy. Every flavour compiles the same RTL, runs through the same cocotb flow and does one item per clock edge, and each is measured twice - once with the randomization disabled - so the report carries both the total run time of the simulation and the randomization on its own, in microseconds per item. Timing samples the whole process group, because a SystemVerilog simulator solves constraints in a separate solver process whose CPU time `getrusage()` never sees. pyuvm and pyvsc are installed by the benchmark into a virtual environment of its own, so nothing in AVL depends on them. Each run writes `report.html`, `RESULTS.md`, `summary.csv` and `results.json`, and the results are summarised under Against Other Frameworks in the Benchmarks chapter of the documentation.

### Performance
 - Start-up: `import avl` no longer imports pandas, numpy, z3, bincopy, yaml, graphviz or tabulate. Each is now loaded the first time the feature that needs it is used - reporting, randomization, memory image I/O, diagrams - through a deferred import stand-in. `import avl` fell from 350.0 ms to 15.7 ms with cocotb already loaded, and the cost of starting a testbench over and above a bare cocotb one from 970.3 ms to 77.3 ms. Nothing about the public API changed; a testbench that uses a deferred feature pays that library's import when it first touches it instead of at start-up.
 - Object and variable creation: values that are fixed for a type - width and mask, numpy scalar types, the format callable, the empty constraint dictionaries - moved from every instance to the class, with an instance taking its own copy only where it differs. A variable's index into the global lookup table is now allocated the first time randomization needs it rather than on construction, the factory is no longer consulted when nothing is registered in it, and the floating point cast no longer suppresses a warning that cannot happen. Building a transaction with six variables fell from 43.92 us to 10.47 us.
 - Randomization: the per-bit randomization clauses are now built once per variable and reused, and their random values come from one draw per variable rather than one per bit. A bit that the hard constraints pin to a single value gets no clause at all - its clause is satisfied in every solution or violated in every one, so removing it leaves the result distribution exactly as it was. Randomizing a constrained packet fell 14.4%, a single variable 35.4%, and a packet whose fields are held to narrow ranges - as a real testbench holds them - 56%.
 - Logging: a record was compared against every record handled since the last flush, which with the default flush level meant around five hundred comparisons per message. The repeats that check exists to drop are now marked on the record itself, in constant time. The loggers carrying AVL's handler are held in a set rather than a list, and a component's full name, which names the logger of every message it writes, is built once and remembered rather than rebuilt from its ancestors each time. Writing a message from a component fell from 12.93 us to 6.18 us, and from six levels down from 21.94 us to 7.22 us. Every log format - csv, json, yaml, txt, md and rst - is byte for byte what it was.

### Fixed
 - examples/: `make sim` from the `examples/` directory failed every example. The shared makefile used `$(PWD)`, which is the directory make was invoked from rather than the example's own, so under the recursive make every example resolved its RTL and Python paths against `examples/`; and cocotb 2.0 stopped exporting `PYTHONPATH` from its own makefiles, so the testbench module was not importable. Now uses `$(CURDIR)` and exports `PYTHONPATH`.
 - Enum(): asking for a variable's Z3 representation more than once warned that it was overriding its own range constraint.
 - avl: `__version__` is now re-exported from the package, so `avl.__version__` works.
 - [#93](https://github.com/projectapheleia/avl/issues/93) List(): clear() left the push event set, so a subsequent blocking_pop() did not block and raised `IndexError: pop from empty list`. The push event is now kept aligned with the contents of the list, which also covers the same failure when the list was emptied by pop()/remove(), and when a List was constructed with initial elements (blocking_pop() blocked despite the data being available). blocking_pop() additionally re-checks the list after waking, so a single push no longer releases more than one waiter.

### Changed
 - avl-coverage-analysis: redesigned HTML report as a single self-contained page with AVL/Apheleia branded styling, a searchable hierarchy browser (tests/merged/ranked → covergroups), and a sortable/filterable/searchable covergroup and bin-detail table, replacing the old multi-page DataTables site. The stats scatter-plot popup is now an in-page modal instead of a separate linked file. No more jQuery/DataTables/Plotly CDN dependency, so reports work fully offline.
 - avl-trace-analysis: matched the same branded, sortable/filterable/searchable table styling and dropped the jQuery/DataTables CDN dependency. Added friendlier errors for missing trace files, invalid `--query` expressions, and unknown `--sort` columns (previously raw Python tracebacks). `--sort` now supports descending order via a leading `-` (e.g. `--sort=-data`).

# [v1.0.1] - 2026-08-03

## Fixed
 - SequenceItem(): a SequenceItem parented by a Sequence was silently re-parented to the Sequencer, so its get_full_name() dropped the sequence's name and diverged from the path Object.__new__ uses for set_override_by_instance()/Factory variables. SequenceItem now keeps its real parent, so both paths agree.
 - SequenceItem(): get_root_sequence() looped forever instead of walking up the parent-sequence chain.

# [v1.0.0] - 2026-06-07

## Fixed
 - [#82](https://github.com/projectapheleia/avl/issues/82) Vanilla Template : Issues with sync_reset and ticker
 - [#88](https://github.com/projectapheleia/avl/issues/88) Coverbin(): getstddev asserts if _count_ <=1
 - [#89](https://github.com/projectapheleia/avl/issues/89) IndexedScoreboard(): Ordering of checks can be improved by threading the before and after ports
 - [#90](https://github.com/projectapheleia/avl/issues/90) Object(): manipulation of _auto_random_ can cause false constraint fails
 - [#85](https://github.com/projectapheleia/avl/issues/85) Imports Steps and TimeUnitWithoutSteps from cocotb.simtime will break with cocotb 2.1

## [v0.5.1] - 2026-03-05

### Added
 - [#80](https://github.com/projectapheleia/avl/issues/80) Constraint Debug: Add mechanism to help user debug unsatisfied constraints

## [v0.5.0] - 2026-02-13

### Fixed
 - [#73](https://github.com/projectapheleia/avl/pull/73) Fix pyright lint errors
 - [#71](https://github.com/projectapheleia/avl/issues/71) Object(): kwargs (name, parent) break __new__
 - [#74](https://github.com/projectapheleia/avl/issues/74) Factory overrides carry over from one test to the other.
 - [#72](https://github.com/projectapheleia/avl/issues/72) Non-Uniform Randomization for Gap Constraints
 - [#75](https://github.com/projectapheleia/avl/issues/75) Randomization time increases faster than linear as avl.Var count increases

## [v0.4.3] - 2026-01-23

### Added
 - Added "value" attribute for structs to be more consistent with Vars. No change in behavior. New way of accessing
 - [#69](https://github.com/projectapheleia/avl/issues/69) Struct(): Support slice operations

### Fixed
 - [#64](https://github.com/projectapheleia/avl/pull/64)   fix: Unsupported 'Self' annotation in python 3.10
 - [#67](https://github.com/projectapheleia/avl/pull/67)   fix(example): Adjust constraint to use z3.ULT
 - [#66](https://github.com/projectapheleia/avl/issues/66) Struct(): to_bits and from_bits does not support nested structs
 - [#68](https://github.com/projectapheleia/avl/pull/68) fix(struct): add suport for nested structs in to_bits and from_bits functions

## [v0.4.2] - 2026-01-18

### Added
 - [#62](https://github.com/projectapheleia/avl/pull/62) Add slice support for vars

### Fixed
 - [#60](https://github.com/projectapheleia/avl/issues/60) Object(): deepcopy deepcopies all Objects() (including _parent_). Should just copy (reference)
 - [#61](https://github.com/projectapheleia/avl/issues/61) Object(): deepcopy attempts to deepcopy hdl handles. These don't pickle so fail
 - [#63](https://github.com/projectapheleia/avl/pull/63)   fix(object): Display correct type hint with pyright


## [v0.4.1] - 2026-01-06

### Fixed
 - [#55](https://github.com/projectapheleia/avl/issues/55) Factory(): Compile regexs to improve performance on get_instance and get_variable
 - [#56](https://github.com/projectapheleia/avl/issues/56) Object(): More generic MutableMapping / MutableSequence and Set handling for printing and variable location
 - [#57](https://github.com/projectapheleia/avl/issues/57) Var(): Move z3 creation to randomize stage to improve performance of object creation when randomization is not needed
 - [#58](https://github.com/projectapheleia/avl/issues/58) Object(): Move Logging functions to class variables to improve __init__ performance
 - [#54](https://github.com/projectapheleia/avl/issues/54) Group parameter in bound Log functions
 - [#59](https://github.com/projectapheleia/avl/issues/59) Trace(): Poor formatting of defaultdict / orderedDict i.e. non-native types

## [v0.4.0] - 2025-12-18

### Fixed
 - [#48](https://github.com/projectapheleia/avl/issues/48) Add print_factory() method to Factory class for AVL
 - [#51](https://github.com/projectapheleia/avl/issues/51) Suggested Change: error on same constraint name
 - [#50](https://github.com/projectapheleia/avl/issues/50) Like avl.Logic, avl.Enum assignment values should be typecasted to int
 - [#46](https://github.com/projectapheleia/avl/issues/46) Randomization fails for bitmask constraints
 - [#40](https://github.com/projectapheleia/avl/issues/40) Redundent call to _cast_ in Var
 - [#39](https://github.com/projectapheleia/avl/issues/39) Incovenient Behavior from Logic Assigning from Certain Types
 - [#41](https://github.com/projectapheleia/avl/issues/41) Issue with factory.set_variable
 - [#52](https://github.com/projectapheleia/avl/issues/52) Memory: Support rotated and non-rotated reads and writes for unaligned access

## [v0.3.3] - 2025-10-11

### Fixed
 - [#38](https://github.com/projectapheleia/avl/issues/38) When splitting constraint optimization you can get mixed min / max as constraints not applied atomically

## [v0.3.2] - 2025-10-10

### Fixed
 - [#37](https://github.com/projectapheleia/avl/issues/37) Improve coverage reporting
 - Tidy up of avl.sh to prevent warning on Mac
 - [#35](https://github.com/projectapheleia/avl/issues/35) Randomization of class with many constraints can hang
 - [#36](https://github.com/projectapheleia/avl/issues/36) Default constraint for floats should have been removed

## [v0.3.1] - 2025-10-04

### Fixed
 - [#34](https://github.com/projectapheleia/avl/issues/34) Randomization optimization break ENUM random with != constraint

## [v0.3.0] - 2025-09-20

### Added
 - [#33](https://github.com/projectapheleia/avl/issues/33) Upgrade to cocotb 2.0
 - [#31](https://github.com/projectapheleia/avl/issues/31) Factory(): Make default option for get_variable optional

### Fixed
 - [#32](https://github.com/projectapheleia/avl/issues/32) Object(): use assignment instead of setattr to set logger methods

## [v0.2.2] - 2025-09-09

### Added
- [#21](https://github.com/projectapheleia/avl/issues/21) Export coverage analysis script as part of release

### Fixed
- [#30](https://github.com/projectapheleia/avl/issues/30) Coverbin(): Handle None values
- [#29](https://github.com/projectapheleia/avl/issues/29) Object(): remove_constraints() not working
- [#28](https://github.com/projectapheleia/avl/issues/28) Object(): Randomization performance when randomizing large variable sets with no constraints
- [#27](https://github.com/projectapheleia/avl/issues/27) Trace(): Lists / Dicts containing Vars() not displayed properly
- [#26](https://github.com/projectapheleia/avl/issues/26) Trace(): Empty trace causing error in report_phase()
- [#25](https://github.com/projectapheleia/avl/issues/25) List(): Clear calls push event causing underflow on blocking_pop()

## [v0.2.1] - 2025-08-05

### Added
- [#19](https://github.com/projectapheleia/avl/issues/19) Add helper issue in struct to detect flattened struct and automatically assign / inspect

### Fixed
- [#20](https://github.com/projectapheleia/avl/issues/20) Randomization limited when using hard or soft constraints dynamically
- [#18](https://github.com/projectapheleia/avl/issues/18) Print left in trace.py

## [v0.2.0] - 2025-08-04

### Added
- [#15](https://github.com/projectapheleia/avl/issues/13) Memory Model Required
- [#13](https://github.com/projectapheleia/avl/issues/13) Trace function

### Fixed
- [#14](https://github.com/projectapheleia/avl/issues/14) Factory.get_variable Specificness Algorithm
    - Added specificity function - but public so can be overridden by user if they have a better mechanism
- [#17](https://github.com/projectapheleia/avl/issues/17) avl.sh doesn't work on macos
- [#16](https://github.com/projectapheleia/avl/issues/16) Uint32 randomized incorrectly - inherits from Logic not Uint
- [#11](https://github.com/projectapheleia/avl/issues/11) Vars have a 'name' attribute whose purpose is unclear
    - Backwards compatible - users will get deprecated warning only
- [#10](https://github.com/projectapheleia/avl/issues/10) Implement setter for the 'value' field of each Var type
- [#9](https://github.com/projectapheleia/avl/issues/9) Cannot access struct fields when using Verilator

## [v0.1.2] - 2025-06-30

### Added
- Examples use symlink to common Makefile for easier maintenance

### Fixed
- [#5](https://github.com/projectapheleia/avl/issues/5) atexit not called by Questa or VCS. Flush log fails at end of sim
- [#6](https://github.com/projectapheleia/avl/issues/6) Copying of sized int and uint fails due to missing width parameter
- [#7](https://github.com/projectapheleia/avl/issues/7) Example makefiles not compatible with Questa and VCS

## [v0.1.1] - 2025-06-26

### Added
- [#4](https://github.com/projectapheleia/avl/issues/4) Improve printing of objects

### Fixed
- [#2](https://github.com/projectapheleia/avl/issues/2) Ticker calling self.log (deprecated function)
- [#3](https://github.com/projectapheleia/avl/issues/3) Copy enum fails due to addition values parameter in __init__

## [v0.1.0] - 2025-06-19

### Added
- First public release.
