#!/usr/bin/env python3
"""List the blocks of a .tap file (standard library only).

    python tools/taplist.py FILE.tap ...

One line per block: the offset in the file, header or data, and for a header the type, the
name and its parameters. A wrong checksum or a cut block is reported.

    offset  block
         0  header  Program         "Hello     "  137 bytes, LINE 10, variables at 137
        21  data    137 bytes
       162  header  Bytes           "code      "  3 bytes at 32768
       183  data    3 bytes

(The same script as tools/taplist.py of the project zxs_bas2tap by the same author.)
"""
import sys
from pathlib import Path

TYPES = ("Program", "Number array", "Character array", "Bytes")


def header_text(block):
    """Type, name and parameters of a header block (flag 00h, 17 bytes, checksum)."""
    kind = block[1]
    name = "".join(chr(b) if 32 <= b <= 126 and b not in b"{}" else "{%02X}" % b
                   for b in block[2:12])             # (control codes, tokens: {XX})
    length, param1, param2 = (block[i] | block[i + 1] << 8 for i in (12, 14, 16))
    if kind == 0:
        line = "LINE %d" % param1 if param1 < 16384 else "no LINE"     # (as the ROM)
        info = "%d bytes, %s, variables at %d" % (length, line, param2)
    elif kind in (1, 2):
        letter = chr(0x60 | block[15] & 0x1F) + ("$" if kind == 2 else "")
        info = "%d bytes, DATA %s()" % (length, letter)
    else:
        info = "%d bytes at %d" % (length, param1)
    return "%-15s %-13s %s" % (TYPES[kind], '"%s"' % name, info)


def list_tap(data):
    """Lines describing the blocks of `data` (the bytes of a .tap file)."""
    lines = ["offset  block"]
    pos = 0
    while pos < len(data):
        if pos + 2 > len(data):
            lines.append("%6d  (1 byte left, no block)" % pos)
            break
        length = data[pos] | data[pos + 1] << 8
        block = data[pos + 2:pos + 2 + length]
        if len(block) < length:
            lines.append("%6d  block of %d bytes, only %d in the file" % (pos, length, len(block)))
            break
        if length < 2:
            text = "block of %d bytes (no flag and checksum)" % length
        elif block[0] == 0 and length == 19 and block[1] < 4:
            text = "header  " + header_text(block)
        elif block[0] == 0xFF:
            text = "data    %d bytes" % (length - 2)
        else:
            text = "block   %d bytes, flag %02Xh" % (length - 2, block[0])
        checksum = 0
        for b in block:
            checksum ^= b
        if length >= 2 and checksum:
            text += "  (wrong checksum)"
        lines.append("%6d  %s" % (pos, text))
        pos += 2 + length
    return lines


def main(args):
    if not args or args[0] in ("-h", "--help"):
        print(__doc__.strip())
        return 0 if args else 2
    for i, name in enumerate(args):
        if len(args) > 1:
            print(("\n" if i else "") + name + ":")
        try:
            data = Path(name).read_bytes()
        except OSError as e:
            print("taplist: %s" % e, file=sys.stderr)
            return 1
        print("\n".join(list_tap(data)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
