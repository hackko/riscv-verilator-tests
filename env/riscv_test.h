/*
 * riscv_test.h - minimal "physical" test environment for the official riscv-tests.
 *
 * The upstream environment (env/p) sets up machine-mode CSRs and trap handlers.
 * PicoRV32 does not implement those CSRs, so this environment keeps only what the tests need:
 *   - an entry point that clears the registers,
 *   - PASS / FAIL reported by writing the `tohost` variable, exactly like upstream:
 *       tohost = 1                    -> PASS
 *       tohost = (TESTNUM << 1) | 1   -> FAIL in sub-test TESTNUM
 * The same binary runs unchanged on PicoRV32 (Verilator) and on Spike, so their
 * instruction traces can be compared one by one.
 */
#ifndef RISCV_TEST_H
#define RISCV_TEST_H

#define RVTEST_RV32U .macro init; .endm
#define RVTEST_RV64U RVTEST_RV32U

/* gp holds the number of the sub-test currently running */
#define TESTNUM gp

#define INIT_XREG \
    li x1, 0;  li x2, 0;  li x3, 0;  li x4, 0;  li x5, 0;  li x6, 0;  li x7, 0;  \
    li x8, 0;  li x9, 0;  li x10, 0; li x11, 0; li x12, 0; li x13, 0; li x14, 0; \
    li x15, 0; li x16, 0; li x17, 0; li x18, 0; li x19, 0; li x20, 0; li x21, 0; \
    li x22, 0; li x23, 0; li x24, 0; li x25, 0; li x26, 0; li x27, 0; li x28, 0; \
    li x29, 0; li x30, 0; li x31, 0;

#define RVTEST_CODE_BEGIN       \
    .section .text.init;        \
    .align 6;                   \
    .globl _start;              \
_start:                         \
    INIT_XREG;                  \
    init;

#define RVTEST_CODE_END         \
    unimp

/* No numeric local labels (1:, 2:) in these macros: the tests use 1f/2f
   themselves (fence_i jumps to "2f") and a label here would capture it. */
#define RVTEST_PASS             \
    fence;                      \
    li TESTNUM, 1;              \
    la t5, tohost;              \
    sw TESTNUM, 0(t5);          \
    j .;

#define RVTEST_FAIL             \
    fence;                      \
    beqz TESTNUM, .;            \
    sll TESTNUM, TESTNUM, 1;    \
    or TESTNUM, TESTNUM, 1;     \
    la t5, tohost;              \
    sw TESTNUM, 0(t5);          \
    j .;

#define EXTRA_DATA

#define RVTEST_DATA_BEGIN                                    \
    EXTRA_DATA                                               \
    .pushsection .tohost,"aw",@progbits;                     \
    .align 6; .global tohost; tohost: .dword 0; .size tohost, 8; \
    .align 6; .global fromhost; fromhost: .dword 0; .size fromhost, 8; \
    .popsection;                                             \
    .align 4; .global begin_signature; begin_signature:

#define RVTEST_DATA_END .align 4; .global end_signature; end_signature:

#endif
