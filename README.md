# riscv-verilator-tests

Runs the **official RISC-V compliance-style tests** ([riscv-tests](https://github.com/riscv-software-src/riscv-tests),
`rv32ui` + `rv32um`, 51 tests) on a **PicoRV32** core simulated with **Verilator**, and
compares every retired instruction against **Spike**, the RISC-V reference simulator.
Then it uses that setup for experiments: core options vs cycles, an injected bug, and a real
deviation of PicoRV32 that the official tests find.

```
  riscv-tests/isa/rv32ui/add.S ─┐
  env/riscv_test.h (PASS/FAIL ──┼─ gcc ─► add.elf ─┬─► test_soc (PicoRV32, Verilator) ─► add.rtl.log
   through tohost)              ┘                  │      RVFI: pc, insn, rd, value         │
                                                   └─► spike --log-commits ───────────► add.spike.log
                                                                                           │
                                        run_suite.py: PASS/FAIL on both + compare logs line by line
```

## Quick start (Ubuntu 24.04 or WSL2)

```bash
bash scripts/setup_ubuntu.sh   # Verilator, riscv64-unknown-elf-gcc, Spike (built from source, once)
make test                      # 51 tests on PicoRV32 and Spike + trace comparison (~10 s)
make experiments               # E1-E4, report in build/experiments.md
```

End of `make test`:

```
test       PicoRV32   cycles  instr   CPI  Spike    trace
add        PASS         1899    459  4.14  PASS     match (459 instr)
...
fence      FAIL#5        330     75  4.40  PASS     DIFF at #66: RTL pc=0x80000108 insn=0x0ff0070f x14=0x00000000 | Spike ...
fence_i    TRAP          249     52  4.79  PASS     match (52 instr)   <- known: PicoRV32 has no Zifencei
ma_data    TRAP          155     35  4.43  TRAP     match (35 instr)   <- known: misaligned access traps on both
...
mulh       PASS         5207    453 11.49  PASS     match (453 instr)

PicoRV32: 48/51 PASS (3 known unsupported)   trace match vs Spike: 50/51
```

## Results

| Finding | Detail |
| --- | --- |
| 48/51 pass | Every RV32I and RV32M arithmetic, branch, load/store and multiply/divide test |
| `fence` fails | **Real deviation**: PicoRV32 writes `rd=0` for a FENCE whose `rd` field is not zero (`0x0ff0070f` clears x14). The spec says those fields are ignored. Found by the official test, located exactly by the trace comparison |
| `fence_i` traps | PicoRV32 does not implement Zifencei (instruction-cache flush). Spike passes it |
| `ma_data` traps | Misaligned loads trap on PicoRV32 (`CATCH_MISALIGN`) and on Spike's default config: same behavior |
| CPI | ~4.1-4.6 for ALU/branches, ~7.8 div/rem, 8-11.5 multiply (iterative), no pipeline |

Experiments (`make experiments`): no barrel shifter = shifts ~14% slower; fast multiplier
= 1.9-2.6x faster multiply tests; an injected memory-system bug is caught by **only 1 of 51**
tests (`sb`), and the trace pinpoints the first wrong load. Details:
[docs/EXPERIMENTOS.md](docs/EXPERIMENTOS.md).

## Files

| File | What it is |
| --- | --- |
| `env/riscv_test.h`, `env/link.ld` | Minimal test environment: no CSRs/trap handlers, PASS/FAIL through `tohost` |
| `rtl/test_soc.sv` | PicoRV32 + 128 KiB RAM + `tohost` detection + RVFI trace ports + experiment parameters |
| `sim/tb.cpp` | Verilator testbench: writes the trace, prints `RESULT status=... cycles=... instret=...` |
| `scripts/run_suite.py` | Compile, run on RTL and Spike, compare traces, print the table |
| `scripts/experiments.py` | E1-E4 |
| `third_party/riscv-tests/` | Official test sources (BSD license), `isa/rv32ui`, `rv32um`, macros |
| `third_party/picorv32/` | The core (ISC license) |

## Learn it

Step-by-step guide in Spanish: **[docs/GUIA.md](docs/GUIA.md)** (how a riscv-test is
built, how PASS/FAIL works, RVFI, Spike commit logs, how to debug a failing test).
Experiments: **[docs/EXPERIMENTOS.md](docs/EXPERIMENTOS.md)**.

## Related projects

- [riscv-basic-soc](https://github.com/hackko/riscv-basic-soc): start here if you have never connected a RISC-V core.
- [mini-npu](https://github.com/hackko/mini-npu): a RISC-V core scheduling a matrix-multiply tile, like an AI accelerator.

## License

MIT for this project's code (`LICENSE`). riscv-tests: BSD (`third_party/riscv-tests/LICENSE`).
PicoRV32: ISC (`third_party/picorv32/LICENSE`).
