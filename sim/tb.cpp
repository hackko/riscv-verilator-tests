// tb.cpp - runs one test on test_soc and writes the retired-instruction trace
//
// Usage: Vtest_soc +firmware=build/tests/add.hex [+log=build/logs/add.rtl.log]
//                  [+max-cycles=N] [+vcd=build/wave.vcd]
// Prints one summary line that scripts/run_suite.py parses:
//   RESULT status=PASS|FAIL|TRAP|TIMEOUT testnum=N cycles=C instret=I

#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <memory>
#include <string>

#include "Vtest_soc.h"
#include "verilated.h"
#if VM_TRACE
#include "verilated_vcd_c.h"
#endif

static std::string plusarg(VerilatedContext *ctx, const char *name) {
    std::string key = std::string(name) + "=";
    const char *m = ctx->commandArgsPlusMatch(key.c_str());
    if (!m || !*m) return "";
    return std::string(m + 1 + key.size());
}

int main(int argc, char **argv) {
    auto ctx = std::make_unique<VerilatedContext>();
    ctx->commandArgs(argc, argv);
    auto top = std::make_unique<Vtest_soc>(ctx.get());

    std::string log_path = plusarg(ctx.get(), "log");
    std::string max_s = plusarg(ctx.get(), "max-cycles");
    unsigned long long max_cycles = max_s.empty() ? 200000 : strtoull(max_s.c_str(), nullptr, 0);

    FILE *log = log_path.empty() ? nullptr : fopen(log_path.c_str(), "w");

#if VM_TRACE
    std::unique_ptr<VerilatedVcdC> tfp;
    std::string vcd = plusarg(ctx.get(), "vcd");
    if (!vcd.empty()) {
        ctx->traceEverOn(true);
        tfp = std::make_unique<VerilatedVcdC>();
        top->trace(tfp.get(), 99);
        tfp->open(vcd.c_str());
    }
#endif

    unsigned long long cycle = 0, instret = 0;
    auto tick = [&] {
        top->clk = 0; top->eval();
#if VM_TRACE
        if (tfp) tfp->dump((uint64_t)(2 * cycle));
#endif
        top->clk = 1; top->eval();
#if VM_TRACE
        if (tfp) tfp->dump((uint64_t)(2 * cycle + 1));
#endif
        cycle++;
        // one line per retired instruction: pc insn [rd value] [store addr data]
        if (top->rvfi_valid) {
            instret++;
            if (log) {
                fprintf(log, "0x%08x 0x%08x", top->rvfi_pc_rdata, top->rvfi_insn);
                if (top->rvfi_rd_addr != 0)
                    fprintf(log, " x%d 0x%08x", top->rvfi_rd_addr, top->rvfi_rd_wdata);
                if (top->rvfi_mem_wmask)
                    fprintf(log, " mem 0x%08x 0x%08x", top->rvfi_mem_addr, top->rvfi_mem_wdata);
                fprintf(log, "\n");
            }
        }
    };

    top->resetn = 0;
    for (int i = 0; i < 5; i++) tick();
    top->resetn = 1;

    const char *status = "TIMEOUT";
    unsigned testnum = 0;
    while (cycle < max_cycles) {
        tick();
        if (top->done) {
            unsigned v = top->tohost_value;
            if (v == 1) status = "PASS";
            else { status = "FAIL"; testnum = v >> 1; }
            break;
        }
        if (top->trap) { status = "TRAP"; break; }
    }
    printf("RESULT status=%s testnum=%u cycles=%llu instret=%llu\n",
           status, testnum, cycle, instret);

#if VM_TRACE
    if (tfp) tfp->close();
#endif
    if (log) fclose(log);
    top->final();
    return strcmp(status, "PASS") == 0 ? 0 : 1;
}
