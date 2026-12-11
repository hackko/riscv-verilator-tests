#!/usr/bin/env python3
"""bin2hex.py - convert a raw binary into one 32-bit little-endian word per line,
the format $readmemh expects for a `logic [31:0] ram[]` array.

Usage: bin2hex.py input.bin output.hex
"""
import sys

data = open(sys.argv[1], "rb").read()
data += b"\x00" * (-len(data) % 4)
with open(sys.argv[2], "w") as f:
    for i in range(0, len(data), 4):
        f.write(f"{int.from_bytes(data[i:i + 4], 'little'):08x}\n")
print(f"{sys.argv[2]}: {len(data) // 4} words")
