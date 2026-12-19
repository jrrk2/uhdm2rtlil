#!/usr/bin/env python3
"""verilator_equiv.py -- prove a read_uhdm netlist against Verilator's.

    SystemVerilog -> Surelog -> UHDM -> read_uhdm (uhdm2rtlil.so) ---+
                                                                     +-> miter
    SystemVerilog -> verilator --struct-only-output (synthesis) -----+

The design is read by the plugin on one side and by Verilator on the other;
Yosys's own Verilog frontend never sees it.  (read_verilog does load the second
side's NETLIST, primitive cells written by Verilator, with the cell definitions
of verilator_cells.v.  Reading those through the plugin as well would let one
plugin bug cancel itself out on the two sides.)

Verdicts, also the last word of <test>/verilator_equiv/result.txt:
  PROVEN        equal in every reachable and unreachable state (induction, or
                lvs_equiv: registers paired by name, one question each)
  BOUNDED       no difference for --seq cycles from the zero / init state
  X_ONLY        differs, but only where read_uhdm's value is X: the source
                leaves it undefined and Verilator, two-state, picks a value
  DROPPED       the same, and read_uhdm left a net undriven that the source
                assigns (uhdm_src_lhs): the reader lost a driver
  CONFLICT      read_uhdm drives a net twice; no miter can judge that
  VL_GAP        differs, but only where Verilator's netlist has no driver, or
                that netlist reads a name it never declares (not compared):
                its synthesis backend lost something, read_uhdm did not
  DIFFERS       a counterexample with both values defined; either side may be
                wrong, so adjudicate it against the source
  PORTS         the two top modules have different ports; nothing was compared
  INCONCLUSIVE  solver timeout, or a cell without a SAT model
  REFUSED       Verilator cannot synthesize the design (verilator_struct.log)
  NO_UHDM       Surelog or read_uhdm produced no netlist
  SKIP          not applicable (VHDL sources, no outputs, tool not built)

Usage: verilator_equiv.py TEST... [--all] [--match SUBSTR] [--jobs N] [--seq N]
                          [--timeout S] [--out FILE.csv]
  TEST is a directory under test/ with dut.sv, dut.v or project.f.
  LVS_EQUIV=<path> (or lvs_equiv on PATH, of fasm2netlist) is tried
  first: it settles large designs that induction and SAT time out on.
Exit: 0 unless a test DIFFERS (or has other PORTS) and is not listed in
verilator_equiv_expected_fail.txt, or a listed one is now PROVEN / BOUNDED.
"""
from __future__ import annotations

import argparse
import collections
import csv
import json
import os
import re
import shutil
import signal
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from core_sweep import classify_undriven
from verilator_struct import DEFAULT_BIN

TEST_DIR = Path(__file__).resolve().parent
ROOT = TEST_DIR.parent
YOSYS = Path(os.environ.get("YOSYS", ROOT / "out/current/bin/yosys"))
PLUGIN = ROOT / "build/uhdm2rtlil.so"
SURELOG = ROOT / "build/third_party/Surelog/bin/surelog"
EXPECTED = TEST_DIR / "verilator_equiv_expected_fail.txt"
GOOD = ("PROVEN", "BOUNDED")
BAD = ("DIFFERS", "DROPPED", "CONFLICT", "PORTS", "ERROR")

# Word-level preparation, the same for both sides.  No `setundef`: a net the
# reader left undriven must stay free, so that the solver can tell it from 0.
PREP = """
proc
flatten
delete t:$check t:$print t:$assert t:$assume t:$cover t:$live t:$fair t:$scopeinfo
opt_clean
check
select -list a:uhdm_src_lhs
memory_map
setundef -init -zero
opt -full
"""


def run(cmd, cwd, log: Path, timeout: int) -> int:
    """Run cmd in its own session, output to log; 124 on timeout."""
    with log.open("w") as fh:
        p = subprocess.Popen([str(c) for c in cmd], cwd=cwd, stdout=fh,
                             stderr=subprocess.STDOUT, start_new_session=True)
        try:
            return p.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            os.killpg(p.pid, signal.SIGKILL)
            p.wait()
            return 124


def yosys(script: str, cwd: Path, stem: Path, timeout: int, plugin=False) -> int:
    ys = stem.with_suffix(".ys")
    ys.write_text(script)
    cmd = [YOSYS] + (["-m", PLUGIN] if plugin else []) + ["-s", ys]
    return run(cmd, cwd, stem.with_suffix(".log"), timeout)


def project(test: Path) -> dict:
    """The test's sources and flags, from project_files.sh like every harness."""
    names = ("SRCS", "TOP", "SURELOG_FLAGS", "LANG", "LIB")
    script = f'source "{TEST_DIR}/project_files.sh"; ' + "; ".join(
        f'printf "%s\\n" "$PROJECT_{n}"' for n in names)
    out = subprocess.run(["bash", "-c", script], cwd=test, text=True,
                         capture_output=True).stdout.split("\n")
    return dict(zip(names, out))


class Side:
    """What the solver setup needs to know about one prepared netlist."""

    def __init__(self, path: Path):
        mods = json.loads(path.read_text())["modules"]
        self.name, mod = next(
            (n, m) for n, m in mods.items() if int(m["attributes"].get("top", "0"), 2))
        self.ports = {n: (p["direction"], len(p["bits"]))
                      for n, p in mod["ports"].items()}
        inputs = {b: (n, i) for n, p in mod["ports"].items()
                  if p["direction"] == "input" for i, b in enumerate(p["bits"])}
        self.clocks, self.latch = set(), False
        for cell in mod["cells"].values():
            t = cell["type"]
            if "dlatch" in t or t in ("$sr", "$dffsr", "$dffsre", "$ff"):
                self.latch = True
            elif "CLK" in cell["connections"]:
                pol = cell["parameters"].get("CLK_POLARITY", "1")[-1]
                for bit in cell["connections"]["CLK"]:
                    self.clocks.add((inputs.get(bit, "internal"), pol))


class Registers:
    """The register bits of a netlist mapped for lvs_equiv: what each is, the
    label lvs_equiv gives it, and every name it could be paired by."""

    def __init__(self, path: Path):
        (mod,) = [m for m in json.loads(path.read_text())["modules"].values()
                  if int(m["attributes"].get("top", "0"), 2)]
        self.kind = {c["connections"]["Q"][0]: (c["type"], c["parameters"]["INIT"][-1])
                     for c in mod["cells"].values() if c["type"] in ("FDRE", "FDCE", "FDPE")}
        self.consts = {(n, i): bit for n, p in mod["ports"].items()
                       for i, bit in enumerate(p["bits"]) if isinstance(bit, str)}
        self.label: dict[int, str] = {}
        self.names: dict[int, set] = {bit: set() for bit in self.kind}
        # The label is the bit's first name, ports before nets
        for group in (mod["ports"], mod["netnames"]):
            for name, net in group.items():
                decl = mod["netnames"].get(name, net)
                offset, width = decl.get("offset", 0), len(net["bits"])
                for i, bit in enumerate(net["bits"]):
                    if bit not in self.kind:
                        continue
                    at = offset + (width - 1 - i if decl.get("upto") else i)
                    self.label.setdefault(
                        bit, name if width == 1 and offset == 0 else f"{name}[{at}]")
                    if not net.get("hide_name"):
                        self.names[bit] |= self.keys(name, i, width)

    @staticmethod
    def keys(name: str, i: int, width: int) -> set:
        """(name, bit) as both sides would write it: `mem[3]`, `mem__3` and
        `mem_inst.mem[3]` are one name, and word 3 is also bits of a flat mem."""
        name = re.sub(r"_inst\.mem(?=\[)", "", name)
        out = {(re.sub(r"[\W_]+", "_", name).strip("_"), i)}
        if m := re.fullmatch(r"(.*?)(?:\[(\d+)\]|__(\d+))", name):
            out.add((re.sub(r"[\W_]+", "_", m[1]).strip("_"),
                     int(m[2] or m[3]) * width + i))
        return out


def pair_registers(u: Registers, v: Registers) -> dict[int, int] | None:
    """read_uhdm's register bits -> Verilator's, one to one, or None.  Any
    pairing that can be proved is a proof, so a wrong guess costs only time."""
    pairs: dict[int, int] = {}
    left, right = set(u.kind), set(v.kind)

    def match(variants) -> None:
        owner: dict = {}
        for bit in right:
            for key in v.names[bit]:
                owner.setdefault(key, set()).add(bit)
        want = {bit: set().union(*(owner.get(k, set()) for k in variants(bit))) for bit in left}
        taken = collections.Counter(next(iter(w)) for w in want.values() if len(w) == 1)
        for bit, w in want.items():
            if len(w) == 1 and taken[next(iter(w))] == 1:
                pairs[bit] = next(iter(w))
        left.difference_update(pairs)
        right.difference_update(pairs.values())

    def without(bit: int, n: int) -> set:
        """Its names without n of the words: Verilator leaves out the names of
        some generate blocks."""
        out = set()
        for name, i in u.names[bit]:
            if name.count("_") < 12:
                words = name.split("_")
                out |= {("_".join(words[:a] + words[a + n:]), i) for a in range(len(words) - n)}
        return out

    match(lambda bit: u.names[bit])
    for n in range(1, 5):
        if left:
            match(lambda bit, n=n: without(bit, n))
    if left or right or any(u.kind[a] != v.kind[b] for a, b in pairs.items()):
        return None
    return pairs


def lvs_proof(test: Path, work: Path, u: Side, ren: str, timeout: int,
              one_clock: bool = True) -> bool:
    """Whether lvs_equiv proves the next state of every register and every
    output equal, as functions of the registers paired by pair_registers().

    With patches/fasm2netlist it compares the registers' clock, clear and preset
    too (reg/C ...).  Without, it accepts another clock or edge, a synchronous
    reset for an asynchronous one, and any two constant outputs: so the cell
    types and the constants are compared here, and several clocks (not
    one_clock) need a reg/C for every register.  Initial values it never
    compares; they are, here.  A negative answer
    means little: the state may never be reached."""
    exe = os.environ.get("LVS_EQUIV") or shutil.which("lvs_equiv")
    if not exe:
        return False
    for side, name in (("uhdm", u.name), ("verilator", "")):
        sel = f"cd {name}\n{ren}cd ..\nhierarchy -top {name}\n" if name else "hierarchy -auto-top\n"
        undriven = "" if name else "setundef -undriven -zero\n"
        if yosys(f"read_rtlil {work}/{side}.il\nsetattr -mod -unset blackbox *\n{sel}"
                 f"{undriven}opt_clean\ntechmap\nsetundef -init -zero\nsetundef -zero\n"
                 "dfflegalize -cell $_DFF_P_ 01 -cell $_DFF_PP0_ 01 -cell $_DFF_PP1_ 01\n"
                 f"abc -lut 6\nopt_clean\ntechmap -map {TEST_DIR}/verilator_lvs_map.v\n"
                 f"opt_clean\nrename -top top\nwrite_json {work}/{side}_lvs.json\n",
                 test, work / f"{side}_lvs", timeout):
            return False
    us, vs = (Registers(work / f"{side}_lvs.json") for side in ("uhdm", "verilator"))
    pairs = pair_registers(us, vs)
    if pairs is None or us.consts != vs.consts:
        return False
    (work / "lvs.map").write_text("".join(
        f"{us.label[a]}\t{vs.label[b]}\n" for a, b in pairs.items()))
    rc = run([exe, "--gold", work / "uhdm_lvs.json", "--gate", work / "verilator_lvs.json",
              "--top", "top", "--map", work / "lvs.map", "--jobs", "4"],
             test, work / "lvs.log", timeout)
    text = (work / "lvs.log").read_text(errors="replace")
    if not one_clock and len(re.findall(r"^  proved  \S+/C(?: =|$)", text, re.M)) != len(pairs):
        return False
    return rc == 0 and re.search(r"^[1-9]\d* proved, 0 differ, 0 unknown", text, re.M) is not None \
        and "unmatched" not in text and "loops broken" not in text


def check_log(log: Path) -> tuple[int, int, int]:
    """(driver conflicts, undriven nets the source assigns, other undriven)."""
    text = log.read_text(errors="replace")
    return (len(re.findall(r"conflicting drivers for|Drivers conflicting with", text)),
            *classify_undriven(text))


def find_top(log: Path) -> str:
    """The design top read_uhdm's `hierarchy -auto-top` settled on."""
    for line in log.read_text(errors="replace").splitlines():
        if line.startswith("Top module:"):
            return line.split("\\")[-1].strip()
    return ""


def check(test_name: str, args) -> tuple[str, str]:
    test = TEST_DIR / test_name
    work = test / "verilator_equiv"
    work.mkdir(exist_ok=True)
    for old in work.glob("*"):
        if old.is_file():
            old.unlink()
    try:
        verdict, detail = compare(test, work, args)
    except Exception as e:  # noqa: BLE001 -- one test must not end the sweep
        verdict, detail = "ERROR", f"harness: {type(e).__name__}: {e}"
    (work / "result.txt").write_text(f"{detail}\n{verdict}\n")
    return verdict, detail


def compare(test: Path, work: Path, args) -> tuple[str, str]:
    prj = project(test)
    srcs = prj["SRCS"].split()
    if not srcs or any(s.lower().endswith((".vhd", ".vhdl")) for s in srcs):
        return "SKIP", "VHDL or no sources"
    if (test / "expect_read_error.txt").exists():
        return "SKIP", "a design read_uhdm must refuse"

    # --- read_uhdm ----------------------------------------------------------
    synth = os.environ.get("SURELOG_SYNTH_FLAG", "-synth").split()
    run([SURELOG, "-parse", "-nobuiltin", "-nocache", "-DSYNTHESIS", "-filterprotected", *synth,
         "-d", "uhdm", "-o", work / "surelog",
         *prj["LANG"].split(), *prj["SURELOG_FLAGS"].split(), *srcs],
        test, work / "surelog.log", args.timeout)
    uhdm = next((work / "surelog").rglob("surelog.uhdm"), None)
    if uhdm is None:
        return "NO_UHDM", "Surelog wrote no UHDM (surelog.log)"
    lib = f"read_verilog -lib {prj['LIB']}\n" if prj["LIB"] else ""
    flag = "-allow-undefined-modules " if prj["LIB"] else ""
    top = f"-top {prj['TOP']}" if prj["TOP"] else "-auto-top"
    rc = yosys(f"read_uhdm {flag}{uhdm}\n{lib}hierarchy -check {top}\n{PREP}"
               f"write_json {work}/uhdm.json\nwrite_rtlil -readable {work}/uhdm.il\n",
               test, work / "uhdm", args.timeout, plugin=True)
    if rc:
        return "NO_UHDM", f"read_uhdm side failed, rc {rc} (uhdm.log)"
    if not re.search(r'"top": "0*1"', (work / "uhdm.json").read_text()):
        return "SKIP", "read_uhdm's design has no top module with contents"
    u = Side(work / "uhdm.json")
    outputs = [n for n, (d, _) in u.ports.items() if d != "input"]
    if not outputs:
        return "SKIP", "no outputs to compare"

    # --- Verilator ----------------------------------------------------------
    top = prj["TOP"] or find_top(work / "uhdm.log")
    cmd = [sys.executable, TEST_DIR / "verilator_struct.py",
           "-o", work / "struct.v", "--mdir", work / "obj", "--top", top]
    if prj["LANG"]:
        cmd.append("--sv")
    rc = run([*cmd, *srcs, *prj["LIB"].split(), "--", *prj["SURELOG_FLAGS"].split()],
             test, work / "verilator_struct.log", args.timeout)
    if rc:
        errs = [ln for ln in (work / "verilator_struct.log").read_text(errors="replace").splitlines()
                if ln.startswith(("%Error", "verilator_struct:"))]
        return "REFUSED", (errs[0] if errs else f"rc {rc}")[:200]
    rc = yosys(f"read_verilog -sv -noblackbox {TEST_DIR}/verilator_cells.v {work}/struct.v\n"
               f"hierarchy -check -top {top}\n{PREP}"
               f"write_json {work}/verilator.json\n"
               f"write_rtlil -readable {work}/verilator.il\n",
               test, work / "verilator", args.timeout)
    if rc:
        return "INCONCLUSIVE", f"Verilator's netlist failed in yosys, rc {rc} (verilator.log)"
    implicit = sorted(set(re.findall(r"Identifier `\\?(\S+)' is implicitly declared",
                                     (work / "verilator.log").read_text(errors="replace"))))
    if implicit:
        return "VL_GAP", "not compared: Verilator's netlist reads undeclared " + \
            ", ".join(implicit)[:120]
    v = Side(work / "verilator.json")

    # --- ports --------------------------------------------------------------
    # An interface port is `\bus.req` from read_uhdm and `bus__req` from
    # Verilator; every other name must agree as it is.  equiv_make pairs by
    # name and passes over what it cannot pair, so a mismatch has to stop here.
    renames = {n: n.replace(".", "__") for n in u.ports if "." in n}
    u_ports = {renames.get(n, n): p for n, p in u.ports.items()}
    if u_ports != v.ports:
        diff = sorted(set(u_ports.items()) ^ set(v.ports.items()))
        return "PORTS", "; ".join(f"{n} {d}[{w}]" for n, (d, w) in diff)[:200]

    # --- solver -------------------------------------------------------------
    # One clock, the same input on both sides: a step is a clock edge.
    # Anything else (two clocks, both edges, a gated clock, a latch): every
    # register is sampled against its own clock.
    clocks = u.clocks | v.clocks
    multi = u.latch or v.latch or len(clocks) > 1 or \
        any(c[0] == "internal" for c in clocks)
    seq_prep = "clk2fflogic" if multi else "async2sync"
    seq = args.seq * 2 if multi else args.seq
    ren = "".join(f"rename \\{a} \\{b}\n" for a, b in renames.items())

    def load(u_prep: str = "", v_prep: str = "setundef -undriven -zero\n") -> str:
        # What nothing drives is free on the read_uhdm side, 0 on Verilator's
        # (two-state).  An empty module reads back as a blackbox.
        return (f"read_rtlil {work}/uhdm.il\ncd {u.name}\n{ren}cd ..\n"
                f"setattr -mod -unset blackbox {u.name}\n{u_prep}"
                f"dffunmap\n{seq_prep}\nopt_clean\nrename -top uhdm\n"
                f"design -stash uhdm\n"
                f"read_rtlil {work}/verilator.il\n{v_prep}"
                f"dffunmap\n{seq_prep}\nopt_clean\nrename -top verilator\n"
                f"design -stash verilator\n"
                "design -copy-from uhdm -as uhdm uhdm\n"
                "design -copy-from verilator -as verilator verilator\n")

    note = f"{seq_prep}, {len(clocks)} clock(s)"
    conflicts, dropped, never = check_log(work / "uhdm.log")
    v_undriven = sum(check_log(work / "verilator.log")[1:])
    if dropped or never or v_undriven:
        note += (f", undriven: read_uhdm {dropped} dropped + {never} never assigned,"
                 f" Verilator {v_undriven}")
    if conflicts:
        return "CONFLICT", f"{conflicts} driver conflicts (uhdm.log)"
    if not (u.latch or v.latch) and lvs_proof(test, work, u, ren, args.timeout, not multi):
        return "PROVEN", f"lvs_equiv; {note}"

    # No -undef: it would accept any value where read_uhdm's is X.
    if yosys(load() + "equiv_make uhdm verilator equiv\nhierarchy -top equiv\n"
             "equiv_simple\nequiv_induct\nequiv_status -assert\n",
             test, work / "induct", args.timeout) == 0:
        return "PROVEN", f"equiv_induct; {note}"

    UNDEF = "setundef -undriven -undef\n"

    def bounded(stem: str, setup: str, gold: str = "") -> str:
        """ok / cex / unknown.  With `gold`, that side's X matches anything."""
        sides, opts = "uhdm verilator", ""
        if gold:
            sides = "-ignore_gold_x " + \
                (sides if gold == "uhdm" else "verilator uhdm")
            opts = "-enable_undef -set-def-inputs "
        yosys(f"{setup}miter -equiv -flatten -make_outputs {sides} miter\n"
              f"hierarchy -top miter\nsat -prove trigger 0 -seq {seq} "
              f"-set-init-zero {opts}-show-ports -timeout {args.timeout} miter\n",
              test, work / stem, args.timeout + 30)
        text = (work / stem).with_suffix(".log").read_text(errors="replace")
        if "no model found: SUCCESS!" in text:
            return "ok"
        return "cex" if "model found: FAIL!" in text else "unknown"

    res = bounded("sat", load())
    if res == "ok":
        return "BOUNDED", f"{seq} steps; {note}"
    if res == "unknown":
        return "INCONCLUSIVE", f"no SAT verdict (sat.log); {note}"
    if bounded("sat_x", load(u_prep=UNDEF), "uhdm") == "ok":
        return ("DROPPED" if dropped else "X_ONLY",
                f"equal wherever read_uhdm is defined, {seq} steps; {note}")
    if v_undriven and bounded("sat_vx", load(v_prep=UNDEF), "verilator") == "ok":
        return "VL_GAP", f"equal wherever Verilator is driven, {seq} steps; {note}"
    return "DIFFERS", f"counterexample in sat.log; {note}"


def discover(match: str) -> list[str]:
    """Every test directory, two levels deep (sv_tests/<name>), but run/."""
    found = []
    for pat in ("*", "*/*"):
        for d in TEST_DIR.glob(pat):
            rel = d.relative_to(TEST_DIR).as_posix()
            if d.is_dir() and not rel.startswith("run/") and match in rel and \
                    any((d / f).exists() for f in ("dut.sv", "dut.v", "project.f")):
                found.append(rel)
    return sorted(found)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("tests", nargs="*")
    ap.add_argument("--all", action="store_true", help="every test under test/")
    ap.add_argument("--match", default="", help="with --all: only names containing this")
    ap.add_argument("--jobs", type=int, default=1)
    ap.add_argument("--seq", type=int, default=12, help="clock cycles of the bounded proof")
    ap.add_argument("--timeout", type=int, default=120, help="seconds, per step")
    ap.add_argument("--out", type=Path, help="write test,verdict,detail as CSV")
    args = ap.parse_args()
    for tool in (YOSYS, PLUGIN, SURELOG):
        if not tool.exists():
            sys.exit(f"missing {tool}: run `make` first")
    vl = os.environ.get("VERILATOR_SYNTH", str(DEFAULT_BIN))
    if not shutil.which(vl):
        sys.exit(f"missing {vl}: run `make verilator-synth` first")
    tests = [Path(t).as_posix() for t in args.tests] or \
        (discover(args.match) if args.all else [])
    if not tests:
        ap.error("name a test, or pass --all")
    for t in tests:
        if not (TEST_DIR / t).is_dir():
            ap.error(f"no such test: {t}")

    expected = set()
    if EXPECTED.exists():
        expected = {ln.split("#")[0].strip()
                    for ln in EXPECTED.read_text().splitlines()} - {""}
    rows, bad, fixed = [], [], []
    with ThreadPoolExecutor(max_workers=args.jobs) as ex:
        futs = {ex.submit(check, t, args): t for t in tests}
        for fut in as_completed(futs):
            t, (verdict, detail) = futs[fut], fut.result()
            rows.append((t, verdict, detail))
            mark = ""
            if verdict in BAD:
                mark = " (known)" if t in expected else " ❌"
                if t not in expected:
                    bad.append(t)
            elif verdict in GOOD and t in expected:
                mark = " ❌ now passes: remove it from " + EXPECTED.name
                fixed.append(t)
            print(f"{verdict:<13}{t}{mark}  [{detail}]", flush=True)
    rows.sort()
    if args.out:
        with args.out.open("w", newline="") as fh:
            csv.writer(fh).writerows([("test", "verdict", "detail"), *rows])
    if len(rows) > 1:
        count = collections.Counter(v for _, v, _ in rows)
        print("\nread_uhdm vs Verilator synthesis: " +
              ", ".join(f"{n} {v}" for v, n in count.most_common()))
        for title, names in (("Unexpected differences", bad),
                             ("Unexpected successes", fixed)):
            if names:
                print(f"{title} ({len(names)}): " + " ".join(sorted(names)))
    return 1 if bad or fixed else 0


if __name__ == "__main__":
    sys.exit(main())
