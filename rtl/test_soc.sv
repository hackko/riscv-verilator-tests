// test_soc.sv - PicoRV32 + RAM, built to run riscv-tests and record an instruction trace
//
//   RAM 128 KiB at 0x8000_0000 (loaded with $readmemh from +firmware=<file.hex>)
//   TOHOST     at 0x8001_0000: a write here ends the test (1 = PASS, (n<<1)|1 = FAIL in test n)
//   RVFI       : the "RISC-V Formal Interface" of PicoRV32. For every retired instruction it
//                reports pc, instruction, destination register and value. The testbench
//                writes it to a log that is compared against Spike.
//
// Parameters (change them from the Makefile to run experiments):
//   BARREL_SHIFTER   1 = shifts in 1 cycle, 0 = one bit per cycle
//   ENABLE_FAST_MUL  1 = single-cycle multiplier, 0 = iterative multiplier
//   INJECT_BUG       1 = a deliberate bug in the memory system (byte stores write the
//                        whole word) to practice debugging with the trace comparison

module test_soc #(
    parameter bit BARREL_SHIFTER  = 1,
    parameter bit ENABLE_FAST_MUL = 0,
    parameter bit INJECT_BUG      = 0
) (
    input  logic        clk,
    input  logic        resetn,
    output logic        trap,
    output logic        done,
    output logic [31:0] tohost_value,

    // retired-instruction trace (from RVFI)
    output logic        rvfi_valid,
    output logic [31:0] rvfi_pc_rdata,
    output logic [31:0] rvfi_insn,
    output logic [4:0]  rvfi_rd_addr,
    output logic [31:0] rvfi_rd_wdata,
    output logic [31:0] rvfi_mem_addr,
    output logic [3:0]  rvfi_mem_wmask,
    output logic [31:0] rvfi_mem_wdata
);
    localparam int          RAM_WORDS = 32768;      // 128 KiB
    localparam logic [31:0] RAM_BASE  = 32'h8000_0000;
    localparam logic [31:0] TOHOST    = 32'h8001_0000;

    logic        mem_valid, mem_instr, mem_ready;
    logic [31:0] mem_addr, mem_wdata, mem_rdata;
    logic [3:0]  mem_wstrb;

    /* verilator lint_off PINCONNECTEMPTY */
    picorv32 #(
        .ENABLE_COUNTERS (1),
        .ENABLE_MUL      (!ENABLE_FAST_MUL),
        .ENABLE_FAST_MUL (ENABLE_FAST_MUL),
        .ENABLE_DIV      (1),
        .BARREL_SHIFTER  (BARREL_SHIFTER),
        .COMPRESSED_ISA  (0),
        .CATCH_MISALIGN  (1),
        .CATCH_ILLINSN   (1),
        .PROGADDR_RESET  (32'h8000_0000),
        .STACKADDR       (32'h8002_0000)
    ) cpu (
        .clk(clk), .resetn(resetn), .trap(trap),
        .mem_valid(mem_valid), .mem_instr(mem_instr), .mem_ready(mem_ready),
        .mem_addr(mem_addr), .mem_wdata(mem_wdata), .mem_wstrb(mem_wstrb), .mem_rdata(mem_rdata),
        .mem_la_read(), .mem_la_write(), .mem_la_addr(), .mem_la_wdata(), .mem_la_wstrb(),
        .pcpi_valid(), .pcpi_insn(), .pcpi_rs1(), .pcpi_rs2(),
        .pcpi_wr(1'b0), .pcpi_rd(32'h0), .pcpi_wait(1'b0), .pcpi_ready(1'b0),
        .irq(32'h0), .eoi(),
        .rvfi_valid(rvfi_valid), .rvfi_order(), .rvfi_insn(rvfi_insn),
        .rvfi_trap(), .rvfi_halt(), .rvfi_intr(), .rvfi_mode(), .rvfi_ixl(),
        .rvfi_rs1_addr(), .rvfi_rs2_addr(), .rvfi_rs1_rdata(), .rvfi_rs2_rdata(),
        .rvfi_rd_addr(rvfi_rd_addr), .rvfi_rd_wdata(rvfi_rd_wdata),
        .rvfi_pc_rdata(rvfi_pc_rdata), .rvfi_pc_wdata(),
        .rvfi_mem_addr(rvfi_mem_addr), .rvfi_mem_rmask(), .rvfi_mem_wmask(rvfi_mem_wmask),
        .rvfi_mem_rdata(), .rvfi_mem_wdata(rvfi_mem_wdata),
        .rvfi_csr_mcycle_rmask(), .rvfi_csr_mcycle_wmask(),
        .rvfi_csr_mcycle_rdata(), .rvfi_csr_mcycle_wdata(),
        .rvfi_csr_minstret_rmask(), .rvfi_csr_minstret_wmask(),
        .rvfi_csr_minstret_rdata(), .rvfi_csr_minstret_wdata(),
        .trace_valid(), .trace_data()
    );
    /* verilator lint_on PINCONNECTEMPTY */

    logic [31:0] ram [0:RAM_WORDS-1];
    initial begin
        string fw;
        if (!$value$plusargs("firmware=%s", fw)) begin
            $display("[soc] ERROR: pass +firmware=<file.hex>");
            $finish;
        end
        $readmemh(fw, ram);
    end

    logic        is_ram;
    logic [14:0] idx;
    assign is_ram = (mem_addr >= RAM_BASE) && (mem_addr < RAM_BASE + 4 * RAM_WORDS);
    assign idx    = mem_addr[16:2];

    always_ff @(posedge clk) begin
        if (!resetn) begin
            mem_ready <= 0; mem_rdata <= 0; done <= 0; tohost_value <= 0;
        end else begin
            mem_ready <= 0;
            if (mem_valid && !mem_ready) begin
                mem_ready <= 1;
                mem_rdata <= is_ram ? ram[idx] : 32'h0;
                if (|mem_wstrb && mem_addr == TOHOST) begin
                    done <= 1;
                    tohost_value <= mem_wdata;
                end
                if (is_ram) begin
                    if (INJECT_BUG && (mem_wstrb == 4'b0001 || mem_wstrb == 4'b0010 ||
                                       mem_wstrb == 4'b0100 || mem_wstrb == 4'b1000)) begin
                        // BUG: a byte store writes all 4 bytes of the word
                        ram[idx] <= mem_wdata;
                    end else begin
                        if (mem_wstrb[0]) ram[idx][ 7: 0] <= mem_wdata[ 7: 0];
                        if (mem_wstrb[1]) ram[idx][15: 8] <= mem_wdata[15: 8];
                        if (mem_wstrb[2]) ram[idx][23:16] <= mem_wdata[23:16];
                        if (mem_wstrb[3]) ram[idx][31:24] <= mem_wdata[31:24];
                    end
                end
            end
        end
    end
endmodule
