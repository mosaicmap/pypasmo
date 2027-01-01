#!/usr/bin/env python3
"""Damaged files for tools/tape2wav.py: it may end only with an error message, never with a
Python traceback, and it must not run for ever.

usage: python tools/devel/tape2wav/fuzz.py [SEED] [--seconds N]
    SEED            the start of the random numbers (default: another one each time, it is
                    printed); the same seed makes the same files
    --seconds N     how long it runs (default 30)

It takes small correct files (.tzx, .pzx, .tap, .wav), changes, deletes or cuts off a few bytes
and converts them. For each kind of traceback it prints how often it came and the start of the
file (hex); write a normal test with it. When one file takes over 45 s, it prints where the
script is and ends: usually an endless loop.
"""
import contextlib
import faulthandler
import io
import random
import sys
import tempfile
import time
import wave
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "tools"))
import tape2wav as t  # noqa: E402


def w(*values):
    return b"".join(v.to_bytes(2, "little") for v in values)


def wav_file():
    """A short stereo .wav with 24 bit noise."""
    out, rnd = io.BytesIO(), random.Random(1)
    with wave.open(out, "wb") as f:
        f.setnchannels(2)
        f.setsampwidth(3)
        f.setframerate(44100)
        f.writeframes(bytes(rnd.randrange(256) for _ in range(6 * 3000)))
    return out.getvalue()


HEAD = b"ZXTape!\x1A\x01\x14"
SEEDS = [
    # a ROM block, a turbo block, a loop with pulses, a direct recording, a pause
    (".tzx", HEAD + b"\x10" + w(10, 3) + b"\xFF\x01\xFE"
     + b"\x11" + w(1500, 500, 700, 600, 1200, 9) + b"\x08" + w(3) + b"\x03\0\0\x5A\0\xFF"
     + b"\x24" + w(2) + b"\x13\x02" + w(50, 60) + b"\x25"
     + b"\x15" + w(79, 1) + b"\x08\x02\0\0\xA5\x5A" + b"\x20" + w(5)),
    # calls, a jump and returns
    (".tzx", HEAD + b"\x26" + w(2, 2, 4) + b"\x23" + w(5) + b"\x13\x01" + w(50) + b"\x27"
     + b"\x13\x01" + w(60) + b"\x27"),
    (".pzx", t.pulses_to_pzx([100, 200, 70000, 300, 300, 300])
     + t.pzx_chunk(b"DATA", w(2, 0x8000, 5) + b"\2\1" + w(40, 50, 60) + b"\x80")),
    (".tap", b"\x03\x00\xFF\x01\xFE"),
    (".wav", wav_file())]


def damage(data, ext, rnd):
    data = bytearray(data)
    for _ in range(rnd.randrange(1, 4)):
        # in a .wav mostly the header: the rest is only sound
        end = min(44, len(data)) if ext == ".wav" and rnd.random() > 0.3 else len(data)
        pos, how = rnd.randrange(end), rnd.randrange(4)
        if how == 0:
            data[pos] = rnd.randrange(256)
        elif how == 1:
            data[pos] = rnd.choice((0, 1, 0x7F, 0x80, 0xFF))
        elif how == 2:
            del data[pos:pos + rnd.randrange(1, 4)]
        else:
            del data[max(pos, 1):]
        if not data:
            data = bytearray(1)
    return bytes(data)


def main(argv):
    if "--help" in argv or "-h" in argv:
        print(__doc__.strip())
        return 0
    seconds = 30
    if "--seconds" in argv:
        k = argv.index("--seconds")
        if k + 1 == len(argv):
            sys.exit("--seconds needs a number")
        seconds, argv = int(argv[k + 1]), argv[:k] + argv[k + 2:]
    seed = int(argv[0]) if argv else random.randrange(10 ** 6)
    print("seed", seed)
    rnd, found, example, count = random.Random(seed), Counter(), {}, 0
    end = time.time() + seconds
    with tempfile.TemporaryDirectory() as folder:
        while time.time() < end:
            ext, data = rnd.choice(SEEDS)
            data = damage(data, ext, rnd)
            source = Path(folder) / ("in" + ext)
            source.write_bytes(data)
            args = [str(source), str(Path(folder) / ("out.pzx" if ext == ".wav" else "out.wav"))]
            if ext == ".wav" and rnd.random() < 0.5:
                args.append("--pulses")
            count += 1
            faulthandler.dump_traceback_later(45, exit=True)
            try:
                with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                    t.main(args)
            except Exception as e:              # t.main catches its own errors
                kind = f"{ext} {type(e).__name__}: {e}"
                found[kind] += 1
                example.setdefault(kind, data[:80].hex())
        faulthandler.cancel_dump_traceback_later()
    for kind, n in found.most_common():
        print(f"{n}x {kind}\n    {example[kind]}")
    print(f"{count} files, {sum(found.values())} tracebacks")
    return int(bool(found))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
