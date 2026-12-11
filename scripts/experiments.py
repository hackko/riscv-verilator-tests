#!/usr/bin/env python3
"""experiments.py - the experiments described in docs/EXPERIMENTOS.md, all in one run.

  E1  Shifter: BARREL_SHIFTER=1 vs 0   -> cycles of the shift tests
  E2  Multiplier: ENABLE_FAST_MUL=0 vs 1 -> cycles of the multiply tests
  E3  Injected bug (byte stores write the whole word) -> which tests catch it, and
      where the trace first differs from Spike
  E4  The FENCE deviation found by the official tests, seen in the trace

Writes a Markdown report to build/experiments.md and prints it.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import run_suite as rs  # noqa: E402

TESTS = {p.stem: p for p in sorted((rs.ISA / "rv32ui").glob("*.S")) + sorted((rs.ISA / "rv32um").glob("*.S"))}


def run(sim, cfg, names, spike=True):
    logs = rs.BUILD / "logs" / cfg
    logs.mkdir(parents=True, exist_ok=True)
    out = {}
    for n in names:
        elf, hexf = rs.compile_test(TESTS[n])
        rl, sl = logs / f"{n}.rtl.log", logs / f"{n}.spike.log"
        r = rs.run_rtl(sim, hexf, rl)
        diff = None
        if spike and rs.Path(rs.SPIKE).exists():
            rs.run_spike(elf, sl)
            _, diff = rs.compare(rs.parse_rtl(rl), rs.parse_spike(sl))
        out[n] = (r, diff)
    return out


def main():
    lines = ["# Experiment report", ""]

    # E1 + E2: core configuration vs cycles
    base, cfg_base = rs.build_sim(1, 0, 0)
    noshift, cfg_noshift = rs.build_sim(0, 0, 0)
    fastmul, cfg_fastmul = rs.build_sim(1, 1, 0)

    shifts = ["sll", "slli", "srl", "srli", "sra", "srai"]
    muls = ["mul", "mulh", "mulhsu", "mulhu"]
    a = run(base, cfg_base, shifts + muls, spike=False)
    b = run(noshift, cfg_noshift, shifts, spike=False)
    c = run(fastmul, cfg_fastmul, muls, spike=False)

    lines += ["## E1 - Barrel shifter", "",
              "| test | cycles BARREL=1 | cycles BARREL=0 | slower |", "| --- | --- | --- | --- |"]
    for n in shifts:
        x, y = a[n][0]["cycles"], b[n][0]["cycles"]
        lines.append(f"| {n} | {x} | {y} | x{y / x:.2f} |")
    lines += ["", "## E2 - Multiplier", "",
              "| test | cycles iterative | cycles FAST_MUL | faster |", "| --- | --- | --- | --- |"]
    for n in muls:
        x, y = a[n][0]["cycles"], c[n][0]["cycles"]
        lines.append(f"| {n} | {x} | {y} | x{x / y:.2f} |")

    # E3: injected bug
    buggy, cfg_bug = rs.build_sim(1, 0, 1)
    allres = run(buggy, cfg_bug, list(TESTS))
    caught = [n for n, (r, _) in allres.items() if r["status"] != "PASS" and n not in rs.KNOWN]
    lines += ["", "## E3 - Injected bug: byte stores write the whole word", "",
              f"Tests that catch it ({len(caught)}): " + ", ".join(caught), ""]
    for n in caught[:4]:
        r, diff = allres[n]
        lines.append(f"- `{n}`: {r['status']} in sub-test {r['testnum']}; first trace difference: "
                     f"{diff or 'n/a (Spike not installed)'}")

    # E4: fence deviation
    f = run(base, cfg_base, ["fence"])
    r, diff = f["fence"]
    lines += ["", "## E4 - FENCE with a non-zero rd field", "",
              f"PicoRV32 result: {r['status']} in sub-test {r['testnum']}.",
              f"First trace difference vs Spike: {diff or 'n/a (Spike not installed)'}"]

    report = "\n".join(lines) + "\n"
    (rs.BUILD / "experiments.md").write_text(report)
    print(report)


if __name__ == "__main__":
    main()
