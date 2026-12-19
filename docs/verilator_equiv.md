# Formal equivalence against Verilator's synthesis backend

`test/verilator_equiv.py` proves the netlist `read_uhdm` builds equal to the
one Verilator's synthesis branch
([openXC7/verilator](https://github.com/openXC7/verilator)) builds
from the same sources.  The plugin reads the design on one side and Verilator
on the other; Yosys's Verilog frontend does not read it.  `read_verilog` only
loads Verilator's output, a netlist of primitive cells.

```bash
make verilator-synth                   # build the pinned revision (several minutes)
make test-verilator                    # every test; MATCH=<substring> selects
cd test && ./verilator_equiv.py simple_counter --seq 20
```

Verdicts are described at the top of the script; logs, both netlists and the
counterexample are in `test/<test>/verilator_equiv/`.  `DIFFERS`, `DROPPED`,
`CONFLICT`, `PORTS` and `ERROR` fail the run unless the test is listed in
`test/verilator_equiv_expected_fail.txt` (one name per line, `#` comments).
`DIFFERS` does not say which side is wrong: adjudicate it against the source.

| File | Role |
|---|---|
| `test/build_frontends.sh verilator` | fetch the pinned revision, apply the patches, build |
| `patches/verilator/*.patch` | fixes to the synthesis backend that the branch does not have yet |
| `test/verilator_struct.py` | run `--struct-only-output`, make the netlist readable by Yosys |
| `test/verilator_cells.v` | the primitive cells, as this revision emits them |
| `test/verilator_equiv.py` | both reads, the proof, the verdict |
| `test/verilator_lvs_map.v` | Yosys cells to the primitives `lvs_equiv` reads |

The Verilator used for co-simulation is a separate installation.
`VERILATOR_SYNTH=<path>` selects another synthesis binary.

## lvs_equiv

Set `LVS_EQUIV=<path to lvs_equiv>` (from fasm2netlist; or have it on `PATH`) to
settle designs that induction and SAT time out on.  It pairs the registers of
the two netlists and asks one combinational question per register and output.
The script pairs them by name, allowing for Verilator's spelling (`mem__3`,
`mem_inst.mem[3]`, generate blocks left out), and tries this first.

Only a proof counts.  "Differs" may be about a state that is never reached, so
the other engines then decide.  Designs with latches are left to them too.

Apply `patches/fasm2netlist` to it
([openXC7/fasm2netlist#9](https://github.com/openXC7/fasm2netlist/pull/9)).  Every flip-flop is then reduced to a plain
D register (an enable or a synchronous reset is logic on its data) whose clock,
clear and preset are compared like its data, as `reg/C`, `reg/CLR`, `reg/PRE`.
Unpatched, it takes a register on another clock or edge, a synchronous reset
for an asynchronous one, and an output stuck at 0 for one stuck at 1, as equal;
the script checks for these itself and leaves designs with several clocks to
the other engines.  Initial values are compared by the script in both cases.

## The patches

The pin is the tip of `synthesis-rebase-20261218`; the patch is
[openXC7/verilator#2](https://github.com/openXC7/verilator/pull/2).  It fixes constructs
the backend got wrong or refused, and makes it report what it used to lose:
before a netlist is written, every net that is read must have a driver, every
variable the source assigns must be assigned in the netlist, and no two drivers
may overlap.  A design it cannot represent is an error (`REFUSED` here), not a
netlist with something missing.  Statements with no hardware meaning
(`$display`, assertions, a testbench's stimulus) are still dropped, with a
warning.

The patches apply to the pinned revision only: with `VERILATOR_SYNTH_REF=<ref>`
that revision is built as it is.  When the branch has the changes, move the pin,
delete the patch and re-record `verilator_equiv_expected_fail.txt`.
Verilator's own tests for them are `t_synth_semantics`, `t_synth_static_bad` and
`t_synth_delay_bad` (in `test_regress`).

## Results

`make test-verilator` with `lvs_equiv` and a 120 s limit, 2026-12-19:

| Verdict | Tests | |
|---|---|---|
| `PROVEN` | 2140 | |
| `BOUNDED`, `X_ONLY`, `VL_GAP` | 14 | no difference found where both sides are defined |
| `INCONCLUSIVE` | 22 | mostly solver time: multipliers, whole ibex cores |
| `DIFFERS`, `PORTS`, `CONFLICT` | 34 | all listed, with the cause, in the expected-failure file |
| `REFUSED` | 252 | Verilator stops with an error |
| `NO_UHDM` | 19 | `read_uhdm` fails or runs out of time |
| `SKIP` | 690 | VHDL (469), or nothing to compare |

The two tests of user-defined primitives were run again after a later fix.
Without the patch or `lvs_equiv`, the pin proves 1841, differs on 80 and
refuses 308.

Not checked by this: the 690 skipped tests, and the insides of a design that
both readers refuse or that reach no output.
