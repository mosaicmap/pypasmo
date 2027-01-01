#!/usr/bin/env python3
"""Check tools/tape2wav.py on real tapes: .tzx -> sound (in memory) -> tape, in both ways.

usage: python tools/devel/tape2wav/check.py [NAME...] [--dir DIR]
    NAME            only the files with one of these texts in the name (default: all)
    --dir DIR       the folder with the .tzx files (default: _tmp/tape2wav/games)

Examples:
    python tools/devel/tape2wav/check.py
    python tools/devel/tape2wav/check.py booty "lode run"

The tapes (games with turbo loaders and protections) are not in the repository, because they
are the work of others: use your own. 44 games take about 2 minutes; no .wav is written.

What is compared:
- without --pulses: every block of the ROM (.tzx block 10h) has to come out exactly, and there
  must not be a block with a right checksum that is not on the tape. A block with a wrong
  checksum is no fault (some protections have one, tape2wav then writes no file);
- with --pulses: the .pzx and .tzx have to have the same edges as the original, each pulse with
  an error of at most 1 sample (80 T-states).
"""
import os
import sys
from array import array
from multiprocessing import Pool
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
GAMES = ROOT / "_tmp" / "tape2wav" / "games"
sys.path.insert(0, str(ROOT / "tools"))
import tape2wav as t  # noqa: E402


class Edges(t.Sound):
    """The times (T-states) when the level changes; silence = low."""
    def __init__(self):
        super().__init__(1)
        self.edges, self.high = [], False

    def add(self, sample, length):
        if (sample == t.HIGH) != self.high:
            self.high = not self.high
            self.edges.append(self.time)
        self.time += length


def edges(data, ext):
    sound = Edges()
    t.PLAY[ext](data, sound)
    sound.pause(500)
    return sound.edges


def check(path):
    data, bad = path.read_bytes(), []
    sound = t.tape_to_samples(data, ".tzx", 44100)
    pulses = t.find_pulses(array("h", [(b - 128) << 8 for b in sound]), 44100)
    # normal
    start = {0x10: 4, 0x11: 18, 0x14: 10}
    tape = [(k, b[start[k]:]) for k, b in t.tzx_blocks(data) if k in start]
    got, left = t.find_blocks(pulses, 44100)
    missing = sum(k == 0x10 and b not in got for k, b in tape)
    garbage = [b for b in got if b not in [x for _, x in tape]]
    if missing:
        bad.append(f"{missing} ROM blocks missing")
    if any(t.checksum_ok(b) for b in garbage):
        bad.append("garbage with a right checksum")
    # --pulses
    lengths, a = t.pulses_to_tstates(pulses, 44100), edges(data, ".tzx")
    for ext, write in ((".pzx", t.pulses_to_pzx), (".tzx", t.pulses_to_tzx)):
        b = edges(write(lengths), ext)
        if len(b) - len(a) == 2:            # 1 ms high after a low last pulse
            b = b[:len(a)]
        if len(a) != len(b):
            bad.append(f"{ext}: {len(b)} edges, not {len(a)}")
        elif any(y - x < 3400 and abs(y - x - q + p) > 85
                 for x, y, p, q in zip(a, a[1:], b, b[1:])):
            bad.append(f"{ext}: a wrong pulse")
    note = f"{len(got)} blocks" + (", turbo: warning" if left > 1000 else "")
    note += f", {len(garbage)} with a wrong checksum" if garbage else ""
    return path.name, note, bad


def main(argv):
    if "--help" in argv or "-h" in argv:
        print(__doc__.strip())
        return 0
    folder = GAMES
    if "--dir" in argv:
        k = argv.index("--dir")
        if k + 1 == len(argv):
            sys.exit("--dir needs a folder")
        folder, argv = Path(argv[k + 1]), argv[:k] + argv[k + 2:]
    names, wrong = [a.lower() for a in argv], 0
    files = [f for f in sorted(folder.glob("*.tzx"))
             if not names or any(n in f.name.lower() for n in names)]
    if not files:
        sys.exit(f"no such .tzx files in {folder}")
    with Pool(max(2, min(8, (os.cpu_count() or 4) // 2))) as pool:
        for name, note, bad in pool.imap(check, files):
            wrong += bool(bad)
            print(f"{'BAD ' if bad else 'ok  '} {name}: {note}", *bad, sep="  ")
    print(f"{len(files)} tapes, {wrong} bad")
    return int(bool(wrong))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
