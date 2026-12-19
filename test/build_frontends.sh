#!/usr/bin/env bash
#
# build_frontends.sh — clone + build the external SystemVerilog frontend(s)
# used by the 4-frontend regression matrix (run_frontend_matrix.py):
#
#   * sv2v (https://github.com/zachjs/sv2v)  — SV → Verilog transpiler
#
# The matrix's `slang` column no longer needs building here: Yosys v0.67 vendors
# the sv-elab frontend (`read_slang`) directly in the binary, built via
# YOSYS_ENABLE_SLANG=ON in the top-level CMake build.  `slang`/`all` are accepted
# for backward compatibility but only build sv2v.
#
# and the formal target of verilator_equiv.py (make test-verilator):
#
#   * verilator (https://github.com/openXC7/verilator, branch `synthesis`) --
#     Verilator with a synthesis backend (--struct-only-output).  NOT the
#     Verilator the co-simulations run: it is installed under build/frontends/
#     and never put on PATH.  Built only when asked for by name; `all` leaves
#     it out (it compiles ABC too, several minutes).
#
# Each is cloned and built under build/frontends/.  The script is idempotent:
# an already-built tool is skipped unless --force is given.
#
# Outputs:
#   build/frontends/sv2v/bin/sv2v    — sv2v binary
#   build/frontends/verilator/install/bin/verilator
#   build/frontends/versions.txt     — cloned commit of each tool
#
# Host prerequisites:
#   sv2v : Haskell Stack   (https://get.haskellstack.org/)
#   verilator : autoconf, flex (+ libfl-dev), bison, help2man
#
# Usage: test/build_frontends.sh [--force] [sv2v|slang|verilator|all]
#        VERILATOR_SYNTH_REF=<branch|commit> builds another revision than the
#        pinned one, e.g. VERILATOR_SYNTH_REF=synthesis for the branch's tip.

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
FRONTENDS_DIR="$PROJECT_ROOT/build/frontends"
YOSYS_CONFIG="$PROJECT_ROOT/out/current/bin/yosys-config"
VERSIONS_FILE="$FRONTENDS_DIR/versions.txt"

SV2V_REPO="https://github.com/zachjs/sv2v"
SV2V_DIR="$FRONTENDS_DIR/sv2v"
SV2V_BIN="$SV2V_DIR/bin/sv2v"

# Pinned: verilator_equiv_expected_fail.txt and verilator_cells.v describe what
# THIS revision writes.  Bump it together with them.
VERILATOR_REPO="https://github.com/openXC7/verilator.git"
VERILATOR_REF="${VERILATOR_SYNTH_REF:-54517bb0033076705fdda31abac3e26c39e0658d}"
VERILATOR_DIR="$FRONTENDS_DIR/verilator"
# Fixes to the synthesis backend that are not on the branch yet.  They are made
# against the pinned revision, so another VERILATOR_SYNTH_REF is built as it is.
VERILATOR_PATCHES=()
if [ -z "${VERILATOR_SYNTH_REF:-}" ]; then
    for p in "$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"/patches/verilator/*.patch; do
        [ -f "$p" ] && VERILATOR_PATCHES+=("$p")
    done
fi
# What an installed build was made from: the revision and the patches
VERILATOR_STAMP="$VERILATOR_REF"
[ "${#VERILATOR_PATCHES[@]}" -eq 0 ] \
    || VERILATOR_STAMP="$VERILATOR_REF+$(cat "${VERILATOR_PATCHES[@]}" | sha256sum | cut -c1-12)"
VERILATOR_BIN="$VERILATOR_DIR/install/bin/verilator"

FORCE=0
WHAT="all"
for arg in "$@"; do
    case "$arg" in
        --force) FORCE=1 ;;
        sv2v|slang|verilator|all) WHAT="$arg" ;;
        -h|--help)
            grep '^#' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
        *) echo "Unknown argument: $arg" >&2; exit 1 ;;
    esac
done

NPROC="$(nproc 2>/dev/null || echo 4)"
mkdir -p "$FRONTENDS_DIR"

# Record the checked-out commit of a cloned tool into versions.txt.
record_version() {
    local name="$1" dir="$2"
    local sha; sha="$(git -C "$dir" rev-parse --short HEAD 2>/dev/null || echo unknown)"
    # Replace any existing line for this tool.
    if [ -f "$VERSIONS_FILE" ]; then
        grep -v "^${name} " "$VERSIONS_FILE" > "$VERSIONS_FILE.tmp" 2>/dev/null || true
        mv "$VERSIONS_FILE.tmp" "$VERSIONS_FILE"
    fi
    echo "${name} ${sha}" >> "$VERSIONS_FILE"
}

# Last-resort: fetch the upstream prebuilt static Linux binary.  Used only when
# the from-source (stack) build can't run here — e.g. GHC's bundled ghc-bignum
# can't link libgmp on hosts without libgmp-dev (only libgmp.so.10 runtime).
sv2v_prebuilt_fallback() {
    echo "▶ Falling back to the prebuilt sv2v release binary…"
    command -v curl >/dev/null 2>&1 || { echo "❌ curl not available for fallback" >&2; return 1; }
    local zip="$SV2V_DIR/sv2v-Linux.zip"
    mkdir -p "$SV2V_DIR/bin"
    curl -sSL -o "$zip" \
        "https://github.com/zachjs/sv2v/releases/latest/download/sv2v-Linux.zip" \
        || { echo "❌ download failed" >&2; return 1; }
    ( cd "$SV2V_DIR" && unzip -o -q "$zip" ) || { echo "❌ unzip failed" >&2; return 1; }
    # Find the freshly-extracted binary, ignoring the destination (bin/sv2v) so a
    # --force re-fetch doesn't pick its own target and `cp` a file onto itself.
    local found
    found="$(find "$SV2V_DIR" -name sv2v -type f ! -path "$SV2V_BIN" 2>/dev/null | head -1)"
    [ -z "$found" ] && { echo "❌ no sv2v binary in release zip" >&2; return 1; }
    cp -f "$found" "$SV2V_BIN"; chmod +x "$SV2V_BIN"
    echo "prebuilt:$found" > "$SV2V_DIR/.sv2v_prebuilt"
    echo "✓ sv2v installed from prebuilt release: $SV2V_BIN"
}

build_sv2v() {
    if [ "$FORCE" -eq 0 ] && [ -x "$SV2V_BIN" ]; then
        echo "✓ sv2v already built: $SV2V_BIN (use --force to rebuild)"
        return 0
    fi
    # SV2V_PREBUILT=1 skips the Haskell/Stack source build entirely and fetches
    # the upstream prebuilt binary.  Use this on CI, where the runner's GHC
    # toolchain probes the C compiler with clang-style flags (`--target=...`,
    # `-Werror`) that gcc rejects — the source build is doomed and only adds
    # noisy errors before falling back to prebuilt anyway.
    if [ "${SV2V_PREBUILT:-0}" = "1" ]; then
        echo "▶ SV2V_PREBUILT=1 — skipping source build, using prebuilt sv2v"
        mkdir -p "$SV2V_DIR"
        sv2v_prebuilt_fallback || return 1
        # Still record a version line so build/frontends/versions.txt exists (the
        # matrix's "Package runtime" step tars it).  Previously the now-removed
        # slang build created this file; the prebuilt sv2v path did not.
        record_version sv2v "$SV2V_DIR"
        return 0
    fi
    if [ ! -d "$SV2V_DIR/.git" ]; then
        echo "▶ Cloning sv2v → $SV2V_DIR"
        rm -rf "$SV2V_DIR"
        git clone "$SV2V_REPO" "$SV2V_DIR" || return 1
    fi
    if command -v stack >/dev/null 2>&1; then
        echo "▶ Building sv2v from source (stack; first build downloads GHC)…"
        if ( cd "$SV2V_DIR" && make -j"$NPROC" ) && [ -x "$SV2V_BIN" ]; then
            record_version sv2v "$SV2V_DIR"
            echo "✓ sv2v built from source: $SV2V_BIN"
            return 0
        fi
        echo "⚠️  sv2v source build failed (likely GHC/libgmp toolchain issue)." >&2
    else
        echo "⚠️  Haskell 'stack' not found — cannot build sv2v from source." >&2
        echo "   (install:  curl -sSL https://get.haskellstack.org/ | sh)" >&2
    fi
    sv2v_prebuilt_fallback || return 1
    record_version sv2v "$SV2V_DIR"
}

# The slang frontend is now built into the yosys binary (YOSYS_ENABLE_SLANG=ON
# in the top-level CMake build), so there is nothing to build here.  Kept as a
# no-op so `build_frontends.sh slang` / `all` still succeed.
build_slang() {
    echo "✓ slang: built into yosys (read_slang, sv-elab) — nothing to build here"
    return 0
}

build_verilator() {
    if [ "$FORCE" -eq 0 ] && [ -x "$VERILATOR_BIN" ] && \
       [ "$(cat "$VERILATOR_DIR/install/.ref" 2>/dev/null)" = "$VERILATOR_STAMP" ]; then
        echo "✓ verilator (synthesis) already built: $VERILATOR_BIN (use --force to rebuild)"
        return 0
    fi
    echo "▶ Fetching $VERILATOR_REPO $VERILATOR_REF"
    [ -d "$VERILATOR_DIR/.git" ] || git init -q "$VERILATOR_DIR" || return 1
    # abc, sdcparse and tatum are submodules the synthesis backend links
    ( cd "$VERILATOR_DIR" \
        && git fetch --depth 1 "$VERILATOR_REPO" "$VERILATOR_REF" \
        && git checkout -q --force --detach FETCH_HEAD \
        && git clean -fdq src test_regress/t \
        && git submodule update --init --recursive --depth 1 ) || return 1
    local p
    for p in "${VERILATOR_PATCHES[@]}"; do
        echo "▶ Applying $(basename "$p")"
        ( cd "$VERILATOR_DIR" && git apply "$p" ) \
            || { echo "❌ $p does not apply to $VERILATOR_REF" >&2; return 1; }
    done
    echo "▶ Building verilator (synthesis)…"
    # VERILATOR_ROOT in the environment would redirect the installed script
    ( cd "$VERILATOR_DIR" && unset VERILATOR_ROOT \
        && autoconf && ./configure --prefix="$VERILATOR_DIR/install" \
        && make -j"$NPROC" && make install ) || return 1
    "$VERILATOR_BIN" --help | grep -q -- --struct-only-output \
        || { echo "❌ built verilator has no --struct-only-output" >&2; return 1; }
    echo "$VERILATOR_STAMP" > "$VERILATOR_DIR/install/.ref"
    record_version verilator "$VERILATOR_DIR"
    echo "✓ verilator (synthesis) built: $VERILATOR_BIN"
}

RC=0
case "$WHAT" in
    verilator) build_verilator || RC=1 ;;
    sv2v)  build_sv2v  || RC=1 ;;
    slang) build_slang || RC=1 ;;
    all)
        build_sv2v  || RC=1
        build_slang || RC=1
        ;;
esac

echo
if [ "$RC" -eq 0 ]; then
    echo "✅ Frontend tools ready. Versions:"
    [ -f "$VERSIONS_FILE" ] && sed 's/^/   /' "$VERSIONS_FILE"
else
    echo "⚠️  One or more frontend tools failed to build (see messages above)."
    echo "   The matrix harness will report those frontends as TOOL_MISSING."
fi
exit $RC
