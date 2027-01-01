#!/usr/bin/env python3
"""Load tapes made by tools/tape2wav.py --pulses in a simulated ZX Spectrum 48K.

usage: python tools/devel/tape2wav/load.py NAME... [--dir DIR] [--out DIR] [--noise N]
    NAME            the .tzx files with one of these texts in the name
    --dir DIR       the folder with the .tzx files (default: _tmp/tape2wav/games)
    --out DIR       the folder for the pictures and snapshots (default: _tmp/tape2wav/load)
    --noise N       a worse sound: rounded edges, hum, 3 % slower and noise of N % (try 3
                    or 10)

Example:
    python tools/devel/tape2wav/load.py trailblazer arkanoid

It needs SkoolKit (https://skoolkit.ca/): python -m pip install skoolkit

Each tape is loaded twice, as it is and converted .tzx -> sound -> .pzx, every pulse through the
loader of the game. Then the program runs 10 s and the screen is saved: NAME.png and
NAME_wav.png. "the same screen" means that it loaded. Another screen is not always a fault: look
at the pictures, a moving text or a random number is enough. 3 tapes take about
half a minute.
"""
import math
import random
import subprocess
import sys
import wave
from array import array
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
LOCAL = ROOT / "_tmp" / "tape2wav"
sys.path.insert(0, str(ROOT / "tools"))
import tape2wav as t  # noqa: E402

RUN = "import sys; from skoolkit import {0}; {0}.main(sys.argv[1:])"


def worse(samples, noise):
    """8 bit samples -> 16 bit samples of a bad recording."""
    rnd, level, out = random.Random(1), 0.0, array("h")
    noises = [int(rnd.gauss(0, noise * 30)) for _ in range(65521)]      # 100 % = the signal
    for i, s in enumerate(samples):
        level += ((s - 128) * 31 - level) * 0.6
        out.append(int(level + 300 * math.sin(i * math.pi / 441)) + noises[i % 65521])  # 50 Hz
    return out


def convert(source, target, noise):
    """.tzx -> .wav -> .pzx with all pulses; the .wav is deleted."""
    rate = 44100 if noise is None else 45423                    # played at 44100: 3 % slower
    samples = t.tape_to_samples(source.read_bytes(), ".tzx", rate)
    samples = array("h", [(s - 128) << 8 for s in samples]) if noise is None else worse(samples, noise)
    if sys.byteorder == "big":
        samples.byteswap()
    wav = target.with_suffix(".wav")
    with wave.open(str(wav), "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(44100)
        f.writeframes(samples.tobytes())
    try:
        t.from_wav_pulses(wav, target)
    finally:
        wav.unlink()


def simulate(tape):
    """Load the tape, run it 10 s; the picture of the screen, or None. SkoolKit takes C:\\... for
    a URL, so it gets only names and runs in the folder."""
    snapshot, picture = tape.with_suffix(".z80"), tape.with_suffix(".png")
    for old in (snapshot, picture):
        old.unlink(missing_ok=True)
    for module, args in (("tap2sna", ["-c", "fast-load=0", "-c", "timeout=900", tape.name, snapshot.name]),
                         ("trace", ["--max-tstates", "35000000", snapshot.name, picture.name])):
        done = subprocess.run([sys.executable, "-c", RUN.format(module), *args], cwd=tape.parent,
                              capture_output=True, text=True)
        if done.returncode:
            print(f"{tape.name}: {module}: {done.stderr.strip().splitlines()[-1:]}")
            return None
    return picture.read_bytes()


def check(source, out, noise):
    name = source.stem.replace(" ", "_")
    original, converted = out / (name + ".tzx"), out / (name + "_wav.pzx")
    original.write_bytes(source.read_bytes())
    convert(source, converted, noise)
    a, b = simulate(original), simulate(converted)
    if a is None or b is None:
        return f"{name}: NOT LOADED"
    return f"{name}: " + ("the same screen" if a == b else f"ANOTHER SCREEN, see {out}")


def main(argv):
    if not argv or "--help" in argv or "-h" in argv:
        print(__doc__.strip())
        return 0 if argv else 2
    options = {"--dir": LOCAL / "games", "--out": LOCAL / "load", "--noise": None}
    names, args = [], iter(argv)
    for a in args:
        if a in options:
            options[a] = next(args, None)
            if options[a] is None:
                sys.exit(f"{a} needs a value")
        else:
            names.append(a.lower())
    try:
        import skoolkit  # noqa: F401
    except ImportError:
        sys.exit("SkoolKit is needed: python -m pip install skoolkit")
    noise = None if options["--noise"] is None else float(options["--noise"])
    files = [f for f in sorted(Path(options["--dir"]).glob("*.tzx"))
             if any(n in f.name.lower() for n in names)]
    if not files:
        sys.exit(f"no such .tzx files in {options['--dir']}")
    out = Path(options["--out"]).resolve()
    out.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(3) as pool:
        for line in pool.map(lambda f: check(f, out, noise), files):
            print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
