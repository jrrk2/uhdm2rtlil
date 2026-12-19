#!/usr/bin/env python3
"""verilator_struct.py -- elaborate SystemVerilog with the Verilator synthesis
backend and write a netlist Yosys can read.

Runs `verilator --struct-only-output` (openXC7/verilator, branch `synthesis`;
built by test/build_frontends.sh) and renames every primitive cell `<cell>` to
`vl_<cell>`, the names of test/verilator_cells.v.  The rename is what keeps a
design's own module called `adder` or `mux2` apart from the cell of the same
name: the emitter gives every primitive a parameter list and every instance of
a user module none (it has specialised them), except for `logical_not`, which
has no parameter; a design that defines a `logical_not` of its own is refused.

Usage: verilator_struct.py -o OUT.v --mdir DIR [--top T] [--sv] SRC... [-- FLAG...]
       FLAG: Surelog-style -I<dir> / -D<def> / +incdir+ / +define+ / -P<p>=<v>;
       others are ignored.
Prints the top module's name on the last line of stdout.
Exit:  0 netlist written, 1 Verilator refused the design, 2 usage / tool missing
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

TEST_DIR = Path(__file__).resolve().parent
DEFAULT_BIN = TEST_DIR.parent / "build/frontends/verilator/install/bin/verilator"

CELLS = set(re.findall(r"^module vl_(\w+)",
                       (TEST_DIR / "verilator_cells.v").read_text(), re.M))
# "  <type> #(" or "  <type> <instance> (", as StructModule::print writes them
INST = re.compile(r"^  (\w+)( #\(.*\))? ([\w$]+) \((?:\);)?$")
MODULE = re.compile(r"^module ([\w$]+)")


# `input logic [7:0] a [0:3],` / `logic [7:0] pinarr_1 [0:1];`
ARRAY = re.compile(r"^(  (?:(?:input|output|inout) )?logic (?:signed )?)(?:\[(\d+):0\] )?"
                   r"([\w$]+) \[(\d+):(\d+)\]([,;]?)$")


def port_dims(tree: dict) -> dict[tuple[str, str], list[tuple[int, bool]]]:
    """(module, port) -> [(size, ascending)] per unpacked dim, outermost first.
    The netlist prints every array as [low:high]; the JSON tree still has the
    declared ranges."""
    def walk(node):
        if isinstance(node, dict):
            yield node
            node = list(node.values())
        if isinstance(node, list):
            for child in node:
                yield from walk(child)

    arrays, refs = {}, {}
    for n in walk(tree):
        if n.get("type") == "UNPACKARRAYDTYPE":
            left, right = map(int, n["declRange"].strip("[]").split(":"))
            arrays[n["addr"]] = (abs(left - right) + 1, left < right, n["refDTypep"])
        elif n.get("type") == "REFDTYPE":
            refs[n["addr"]] = n.get("refDTypep")
    out = {}
    for mod in tree.get("modulesp", []):
        for var in walk(mod.get("stmtsp", [])):
            if var.get("type") != "VAR" or var.get("direction", "NONE") == "NONE":
                continue
            dims, t = [], var.get("dtypep")
            while t in arrays or t in refs:
                if t in arrays:
                    size, ascending, t = arrays[t]
                    dims.append((size, ascending))
                else:
                    t = refs[t]
            if dims:
                out[mod["name"], var["name"]] = dims
    return out


def flatten_arrays(text: str, top: str, dims: dict) -> str:
    """Pack the unpacked array ports (and the arrays wired to them): Yosys has
    no unpacked ports.  Elsewhere the emitter has already split or inferred
    every array.

    Inside the netlist the lowest index is at the LSB end, element k being the
    k-th one counting every dimension from its low bound, as the emitter counts
    them.  A port of the TOP module is laid out as declared, the leftmost
    element at the MSB end, as read_uhdm does: the body uses a low-first copy
    `vl_low_<port>`."""
    out = []
    for mod in re.split(r"(?m)^(?=module )", text):
        arrays, is_top = {}, mod.startswith((f"module {top} ", f"module {top};"))
        copies = []

        def declare(line: str) -> str:
            m = ARRAY.match(line)
            if not m:
                return line
            head, msb, name, lo, hi, end = m.groups()
            width, count = int(msb or 0) + 1, int(hi) - int(lo) + 1
            alias = name
            shape = dims.get((top, name), [])
            if is_top and any(ascending for _, ascending in shape):
                alias = f"vl_low_{name}"
                copies.append(f"  logic [{width * count - 1}:0] {alias};")
                for k in range(count):
                    # k -> per-dimension offsets -> place in the declared order
                    place, rest, stride = 0, k, 1
                    for size, ascending in reversed(shape):
                        rest, off = divmod(rest, size)
                        place += stride * (size - 1 - off if ascending else off)
                        stride *= size
                    pair = [f"{alias}[{k * width} +: {width}]",
                            f"{name}[{place * width} +: {width}]"]
                    if "output" in head:
                        pair.reverse()
                    copies.append(f"  assign {pair[0]} = {pair[1]};")
            arrays[name] = (width, int(lo), alias)
            return f"{head}[{width * count - 1}:0] {name}{end}"

        mod = "\n".join(map(declare, mod.split("\n")))
        if arrays:
            def select(m: re.Match) -> str:
                width, lo, alias = arrays[m.group(1)]
                if m.group(2) is None:
                    return alias
                base = (int(m.group(2)) - lo) * width
                if m.group(3) is None:
                    return f"{alias}[{base} +: {width}]"
                return f"{alias}[{base + int(m.group(3))} +: {m.group(4) or 1}]"

            names = "|".join(map(re.escape, arrays))
            use = re.compile(rf"(?<![\w$.])({names})(?![\w$])"
                             r"(?:\[(\d+)\](?:\[(\d+)(?: \+: (\d+))?\])?)?")
            head, sep, body = mod.partition("\n);\n")
            lines = [ln if ln.startswith("  logic ") else use.sub(select, ln)
                     for ln in body.split("\n")]
            mod = head + sep + "".join(c + "\n" for c in copies) + "\n".join(lines)
        out.append(mod)
    return "".join(out)


def verilator_flags(flags: list[str]) -> list[str]:
    out = []
    for f in flags:
        if f.startswith(("-I", "-D", "+incdir+", "+define+")):
            out.append(f)
        elif f.startswith("-P"):
            out.append("-G" + f[2:])
    return out


def rename_cells(text: str) -> tuple[str, list[str]]:
    """(netlist with vl_ cells, names of the modules nothing instantiates)."""
    modules = module_names(text)
    if "logical_not" in modules:
        sys.exit("verilator_struct: the design defines a module `logical_not`, "
                 "which its netlist cannot tell from the cell")
    used, out = set(), []
    for line in text.splitlines():
        m = INST.match(line)
        if m:
            name, params = m.group(1), m.group(2)
            if name in CELLS and (params or name == "logical_not"):
                line = f"  vl_{line[2:]}"
            elif name in modules:
                used.add(name)
            elif params:
                # a cell the emitter gained and verilator_cells.v has not
                sys.exit(f"verilator_struct: unknown cell `{name}`; "
                         "add it to test/verilator_cells.v")
        out.append(line)
    return "\n".join(out) + "\n", [m for m in modules if m not in used]


def module_names(text: str) -> list[str]:
    return [m.group(1) for m in map(MODULE.match, text.splitlines()) if m]


def main() -> int:
    argv = sys.argv[1:]
    flags: list[str] = []
    if "--" in argv:
        i = argv.index("--")
        argv, flags = argv[:i], argv[i + 1:]
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("-o", "--output", required=True, type=Path)
    ap.add_argument("--mdir", required=True, type=Path,
                    help="Verilator's build directory; memory images land here")
    ap.add_argument("--top", default="")
    ap.add_argument("--sv", action="store_true",
                    help="SystemVerilog only: no retry as Verilog-2005")
    ap.add_argument("srcs", nargs="+")
    args = ap.parse_args(argv)

    exe = os.environ.get("VERILATOR_SYNTH", str(DEFAULT_BIN))
    if not Path(exe).exists():
        print(f"verilator_struct: {exe} not built "
              "(run test/build_frontends.sh verilator)", file=sys.stderr)
        return 2
    args.output.unlink(missing_ok=True)
    raw = args.mdir / "struct.v"
    args.mdir.mkdir(parents=True, exist_ok=True)
    # SYNTHESIS defined and VERILATOR not, as read_verilog has them: both sides
    # of the comparison must read the same `ifdef branches.
    tree = args.mdir / "tree.json"
    cmd = [exe, "--struct-only-output", str(raw), "--json-only-output", str(tree),
           "--json-only-meta-output", str(args.mdir / "meta.json"), "--Mdir", str(args.mdir),
           "-Wno-fatal", "-Wno-lint", "-Wno-style",
           "-DSYNTHESIS", "-UVERILATOR"]
    if args.top:
        cmd += ["--top-module", args.top]
    cmd += verilator_flags(flags)
    # Verilog sources may use SystemVerilog keywords as names
    langs = [[]] if args.sv else [[], ["--language", "1364-2005"]]
    for lang in langs:
        raw.unlink(missing_ok=True)
        p = subprocess.run(cmd + lang + args.srcs, text=True,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        print("$ " + " ".join(cmd + lang + args.srcs))
        print(p.stdout, end="")
        if p.returncode == 0 and raw.exists():
            break
    else:
        return 1

    text, roots = rename_cells(raw.read_text())
    if args.top and args.top in module_names(text):
        roots = [args.top]
    if len(roots) != 1:
        print(f"verilator_struct: cannot pick a top module among {roots}; pass --top")
        return 1
    if any(map(ARRAY.match, text.splitlines())):
        text = flatten_arrays(text, roots[0], port_dims(json.loads(tree.read_text())))
    args.output.write_text(text)
    print(roots[0])
    return 0


if __name__ == "__main__":
    sys.exit(main())
