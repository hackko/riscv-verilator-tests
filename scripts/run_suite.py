#!/usr/bin/env python3
"""run_suite.py - run the official riscv-tests (rv32ui + rv32um) on PicoRV32 and on Spike.

For every test:
  1. compile it with the minimal environment in env/
  2. run it on PicoRV32 in Verilator, recording the retired-instruction trace (RVFI)
  3. run the same ELF on Spike with --log-commits
  4. compare both traces instruction by instruction and report the first difference

Usage:
  python3 scripts/run_suite.py                     # whole suite, default core config
  python3 scripts/run_suite.py --only add sb mul   # some tests
  python3 scripts/run_suite.py --barrel 0 --fastmul 1 --bug 1
  python3 scripts/run_suite.py --no-spike          # only PicoRV32
"""
import argparse
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ISA = ROOT / "third_party" / "riscv-tests" / "isa"
BUILD = ROOT / "build"
CC = "riscv64-unknown-elf-gcc"
OBJCOPY = "riscv64-unknown-elf-objcopy"
SPIKE = shutil.which("spike") or "/opt/riscv/bin/spike"

CFLAGS = ["-march=rv32im_zicsr_zifencei", "-mabi=ilp32", "-static", "-mcmodel=medany",
          "-fvisibility=hidden", "-nostdlib", "-nostartfiles",
          f"-I{ROOT / 'env'}", f"-I{ISA / 'macros' / 'scalar'}", f"-T{ROOT / 'env' / 'link.ld'}"]

# Tests that need features this simple environment / core does not provide, and why.
KNOWN = {
    "fence":   "REAL DEVIATION: PicoRV32 writes rd=0 on a FENCE whose rd field is not zero "
               "(spec: rd is ignored). See docs/EXPERIMENTOS.md",
    "fence_i": "needs FENCE.I (self-modifying code): Spike passes, PicoRV32 has no Zifencei and traps on fence.i",
    "ma_data": "misaligned load: both PicoRV32 (CATCH_MISALIGN) and Spike trap on the same instruction; no trap handler in this env",
}


def sh(cmd, **kw):
    return subprocess.run(cmd, capture_output=True, text=True, **kw)


def build_sim(barrel, fastmul, bug):
    cfg = f"b{barrel}_m{fastmul}_bug{bug}"
    r = sh(["make", "-C", str(ROOT), "sim", f"BARREL={barrel}", f"FASTMUL={fastmul}", f"BUG={bug}"])
    if r.returncode != 0:
        sys.exit(r.stdout[-3000:] + r.stderr[-3000:])
    return BUILD / f"sim_{cfg}" / "Vtest_soc", cfg


def compile_test(src):
    name = src.stem
    out = BUILD / "tests"
    out.mkdir(parents=True, exist_ok=True)
    elf, binf, hexf = out / f"{name}.elf", out / f"{name}.bin", out / f"{name}.hex"
    r = sh([CC, *CFLAGS, str(src), "-o", str(elf)])
    if r.returncode != 0:
        return None, r.stderr
    sh([OBJCOPY, "-O", "binary", str(elf), str(binf)])
    data = binf.read_bytes()
    data += b"\0" * (-len(data) % 4)
    hexf.write_text("".join(f"{int.from_bytes(data[i:i+4], 'little'):08x}\n"
                            for i in range(0, len(data), 4)))
    return elf, hexf


def run_rtl(sim, hexf, log):
    r = sh([str(sim), f"+firmware={hexf}", f"+log={log}"], timeout=120)
    m = re.search(r"RESULT status=(\w+) testnum=(\d+) cycles=(\d+) instret=(\d+)", r.stdout)
    if not m:
        return dict(status="ERROR", testnum=0, cycles=0, instret=0)
    return dict(status=m[1], testnum=int(m[2]), cycles=int(m[3]), instret=int(m[4]))


SPIKE_MAX_INSTR = 200_000


def run_spike(elf, log):
    # -l adds the disassembly and *exception* lines; --log-commits adds the
    # register/memory writes we compare against. --instructions caps the run:
    # this minimal env has no trap handler, so after an exception Spike jumps to
    # mtvec=0 and would keep faulting until the limit.
    r = sh([SPIKE, "--isa=rv32im_zicsr_zifencei", "-m0x80000000:0x20000",
            f"--instructions={SPIKE_MAX_INSTR}", "-l", "--log-commits",
            f"--log={log}", str(elf)], timeout=60)
    with log.open(errors="replace") as f:
        head = [next(f, "") for _ in range(SPIKE_MAX_INSTR)]
    if any("exception" in line for line in head):
        return dict(status="TRAP", testnum=0)
    if r.returncode != 0:
        return dict(status="FAIL", testnum=r.returncode)   # Spike exits with tohost >> 1
    if sum(1 for line in head if line) >= SPIKE_MAX_INSTR:
        return dict(status="TIMEOUT", testnum=0)
    return dict(status="PASS", testnum=0)


# ---------------- trace parsing and comparison ----------------
# RTL log line:   0x80000004 0x00000093 x1 0x00000000 [mem 0x... 0x...]
# Spike log line: core   0: 3 0x80000004 (0x00000093) x1  0x00000000 [mem 0x... 0x...]
def parse_rtl(path):
    out = []
    for line in path.read_text().splitlines():
        t = line.split()
        pc, insn = int(t[0], 16), int(t[1], 16)
        rd = int(t[3], 16) if len(t) > 3 and t[2].startswith("x") else None
        reg = int(t[2][1:]) if rd is not None else None
        out.append((pc, insn, reg, rd))
    return out


SPIKE_RE = re.compile(r"core\s+\d+:\s+\d+\s+0x([0-9a-f]+)\s+\(0x([0-9a-f]+)\)(.*)")
REG_RE = re.compile(r"\bx(\d+)\s+0x([0-9a-f]+)")


def parse_spike(path, max_lines=200_000):
    out = []
    with path.open(errors="replace") as f:
        for n, line in enumerate(f):
            if n >= max_lines:        # a trapped run can leave a log of millions of lines
                break
            m = SPIKE_RE.match(line)
            if not m:
                continue
            pc = int(m[1], 16)
            if pc < 0x80000000:       # skip Spike's boot ROM (0x1000) and the trap loop at 0
                continue
            insn = int(m[2], 16)
            r = REG_RE.search(m[3])
            reg = int(r[1]) if r and int(r[1]) != 0 else None
            val = (int(r[2], 16) & 0xFFFFFFFF) if reg is not None else None
            out.append((pc, insn, reg, val))
    return out


def compare(rtl, spk):
    """Return (n_compared, None) if equal, or (index, description) of the first difference.

    Spike may log a few extra iterations of the final `j 1b` loop before it notices
    tohost, so its trace can be longer; every RTL instruction must still match."""
    if not rtl:
        return 0, "empty RTL trace"
    n = min(len(rtl), len(spk))
    for i in range(n):
        a, b = rtl[i], spk[i]
        if a != b:
            def fmt(e):
                s = f"pc=0x{e[0]:08x} insn=0x{e[1]:08x}"
                return s + (f" x{e[2]}=0x{e[3]:08x}" if e[2] is not None else "")
            return i, f"#{i}: RTL {fmt(a)}  |  Spike {fmt(b)}"
    if len(spk) < len(rtl):
        return n, f"Spike trace ends after {len(spk)} instr, RTL has {len(rtl)}"
    return n, None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", nargs="*", help="test names, e.g. add sb mul")
    ap.add_argument("--barrel", type=int, default=1)
    ap.add_argument("--fastmul", type=int, default=0)
    ap.add_argument("--bug", type=int, default=0)
    ap.add_argument("--no-spike", action="store_true")
    ap.add_argument("--quiet", action="store_true", help="print only the summary")
    args = ap.parse_args()

    sim, cfg = build_sim(args.barrel, args.fastmul, args.bug)
    use_spike = not args.no_spike and Path(SPIKE).exists()
    tests = sorted((ISA / "rv32ui").glob("*.S")) + sorted((ISA / "rv32um").glob("*.S"))
    if args.only:
        tests = [t for t in tests if t.stem in args.only]

    logs = BUILD / "logs" / cfg
    logs.mkdir(parents=True, exist_ok=True)
    rows, n_pass, n_match, n_known = [], 0, 0, 0
    if not args.quiet:
        print(f"config {cfg}   spike: {'yes' if use_spike else 'no'}")
        print(f"{'test':<10} {'PicoRV32':<9} {'cycles':>7} {'instr':>6} {'CPI':>5}  "
              f"{'Spike':<8} trace")

    for src in tests:
        name = src.stem
        elf, hexf = compile_test(src)
        if elf is None:
            print(f"{name:<10} COMPILE ERROR\n{hexf}")
            continue
        rtl_log, spk_log = logs / f"{name}.rtl.log", logs / f"{name}.spike.log"
        r = run_rtl(sim, hexf, rtl_log)
        cpi = r["cycles"] / r["instret"] if r["instret"] else 0
        s = run_spike(elf, spk_log) if use_spike else dict(status="-", testnum=0)

        trace = "-"
        if use_spike and rtl_log.exists() and spk_log.exists():
            idx, diff = compare(parse_rtl(rtl_log), parse_spike(spk_log))
            trace = f"match ({idx} instr)" if diff is None else f"DIFF at {diff}"
            n_match += diff is None

        status = r["status"] + (f"#{r['testnum']}" if r["status"] == "FAIL" else "")
        sstat = s["status"] + (f"#{s['testnum']}" if s["status"] == "FAIL" else "")
        note = f"  <- known: {KNOWN[name]}" if name in KNOWN and r["status"] != "PASS" else ""
        n_pass += r["status"] == "PASS"
        n_known += bool(note)
        if not args.quiet:
            print(f"{name:<10} {status:<9} {r['cycles']:>7} {r['instret']:>6} {cpi:>5.2f}  "
                  f"{sstat:<8} {trace}{note}")
        rows.append((name, r, s, trace))

    total = len(rows)
    print(f"\nPicoRV32: {n_pass}/{total} PASS ({n_known} known unsupported)"
          + (f"   trace match vs Spike: {n_match}/{total}" if use_spike else ""))
    print(f"logs: {logs.relative_to(ROOT)}/<test>.rtl.log and <test>.spike.log")
    unexpected = [n for n, r, _, _ in rows if r["status"] != "PASS" and n not in KNOWN]
    sys.exit(1 if unexpected else 0)


if __name__ == "__main__":
    main()
