#!/usr/bin/env python3
r"""Fuzzing: assemble thousands of small random sources with pypasmo and with the real
Pasmo 0.5.5 and compare the results.

What it is for: the tests check what somebody thought of. Random sources also try odd
combinations that nobody would write by hand (a macro parameter after "&", a REPT in a
skipped IF ...). Each case ends in one of these ways:

    same            the same code and the same symbols
    both error      both refuse the source (the text of the message is not compared)
    documented      a difference that is in doc/pasmo-differences.md (the table KNOWN below)
    UNEXPLAINED     another difference: a bug of pypasmo, or a difference that has to be
                    documented (and then added to KNOWN)
    CRASH           pypasmo ended with a Python traceback: always a bug

Run it before a release and after a change in the lexer, expressions, macros, directives or
instructions. It is not a part of tests/run_tests.py: it needs Pasmo, and its sources are
different in each run. For each bug it finds, write a normal test with the short source.

usage: python tools/devel/fuzz_pasmo.py [KIND...] [options] [-- PASMO OPTIONS]
    KIND            what to generate (default: all):
                      ins      one instruction with random operands
                      expr     expressions: operators, brackets, precedence
                      num      number formats ($1F, 1Fh, &X101, 0x1F ...)
                      lex      random characters
                      macarg   macro arguments and parameters in the body
                      struct   nested IF, REPT, IRP, MACRO, PROC, labels, ORG
    --count N       sources of each kind (default 1000, together about half a minute)
    --seed N        the start of the random numbers; the same seed gives the same sources
                    (default: another one each time, it is printed)
    --show N        examples printed for each group of differences (default 2)
    --known         print examples of the documented differences too
    --shrink        make the UNEXPLAINED sources shorter: leave out lines as long as the
                    difference stays
    --file FILE     no random sources, take them from FILE, separated by lines "----"
    --no-pasmo      only look for a CRASH of pypasmo (Pasmo is not needed)
    --pasmo PATH    a ready Pasmo 0.5.5 (on Windows: its path inside WSL)
    PASMO OPTIONS   --nocase, --alocal, --bracket: for both assemblers

Examples:
    python tools/devel/fuzz_pasmo.py
    python tools/devel/fuzz_pasmo.py struct macarg --count 5000 --shrink
    python tools/devel/fuzz_pasmo.py struct --seed 42 -- --alocal

How it works: Pasmo 0.5.5 has no Windows build, so on Windows it runs in WSL (on Linux
directly). The first run builds it from pasmo_0.5.5_orig/ (g++ and make, about 20 s) into
~/.cache/pypasmo_fuzz; delete that folder to get rid of it. To start WSL for each source
would be slow, so this script starts itself once in WSL (--worker), gets all the sources
as JSON and runs Pasmo in 4 threads. pypasmo runs with --pasmo-syntax-055, so its own
directives do not count as differences.

The exit code is 1 when there is something UNEXPLAINED or a CRASH.
"""
import argparse
import collections
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from itertools import repeat
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCES = ROOT / "pasmo_0.5.5_orig" / "pasmo-0.5.5_src.tar.gz"
BUILD = "~/.cache/pypasmo_fuzz"

# The differences of doc/pasmo-differences.md: (who reports an error or what is different,
# regular expression for the message, regular expression for the source, the reason). Keep
# the expressions narrow: a wide one would hide new bugs. The sources avoid the documented
# differences that can not be told by the message (a nested "m2: MACRO", the operator ==,
# a macro argument with a comma inside brackets, a shift by 32 and more bits, IFDEF of a later
# label in a source with 3 passes).
ONLY_PASMO, ONLY_PYPASMO = "only Pasmo reports an error", "only pypasmo reports an error"
OTHER_CODE, OTHER_SYMBOLS = "other code", "other symbols"
KNOWN = [
    (ONLY_PASMO, r"End line expected but ','", r"^ (SUB|AND|OR|XOR|CP) A,", "SUB A,B = SUB B"),
    (ONLY_PASMO, r"Invalid operand|Expected ',' but '\(eol\)'", r"^ (ADD|ADC|SBC) [^,]+$", "ADD B = ADD A,B"),
    (ONLY_PASMO, r"Relative jump out of range", r"\b(JR|DJNZ) ", "JR across the 64 KB boundary, JR by -128"),
    (ONLY_PASMO, r"Expected '\]' but", r"\[5\]", "[n] where the instruction has no memory form"),
    (ONLY_PASMO, r".", r"^ EX AF,AF$", "EX AF,AF = EX AF,AF'"),
    (ONLY_PASMO, r".", r"^ OUT \(C\),0$|^ IN F,\(C\)$|^ IN \(C\)$", "OUT (C),0 and IN F,(C)"),
    (ONLY_PASMO, r".", r"^ (RLC|RES|SET)\b.*\(I[XY][^)]*\),[A-EHL]$", "RLC (IX+d),r"),
    (ONLY_PASMO, r"Invalid use of name in autolocal mode", r"^ local .*_l", "LOCAL _name with --alocal"),
    (ONLY_PASMO, r"Expected '\)' but '\(eol\)'", r"\(.*\bnul\b", "NUL inside brackets"),
    (ONLY_PASMO, r".", r"##", "## pastes a parameter as it is written"),
    (ONLY_PYPASMO, r".", r"##", "## pastes a parameter as it is written"),
    (OTHER_CODE, r"", r"##", "## pastes a parameter as it is written"),
    (OTHER_SYMBOLS, r"", r"##", "## pastes a parameter as it is written"),
    (ONLY_PYPASMO, r"invalid operands: RET", r"^ RET ", "RET with an extra operand"),
    (ONLY_PYPASMO, r"can not be used with IX/IY|invalid combination of reg|need \(IX\+d\)", r"I[XY][HL]",
     "an index half register with (HL), H, L or a shift"),
    (ONLY_PYPASMO, r"is greater than FFFFh", r"", "a number above FFFFh"),
    (ONLY_PYPASMO, r"invalid number 0\$*x\$*0\$*x", r"", "0x0x10"),
    (ONLY_PYPASMO, r"instruction expected|invalid number|unterminated string", r"^[0-9]+[^\s;0-9]",
     "a line number without a space after it"),
]


# --- Random sources ---------------------------------------------------------------------
# Each generator returns one source. They prefer names and values that can go wrong: short
# numbers with letters, reserved words, undefined and repeated labels.
class Sources:
    MNEMONICS = ("LD ADD ADC SUB SBC AND XOR OR CP INC DEC RLC RRC RL RR SLA SRA SLL SRL BIT RES SET JP JR "
                 "DJNZ CALL RET RST IM PUSH POP EX IN OUT NOP EXX LDIR NEG").split()
    TWO_OPERANDS = "LD ADD ADC SUB SBC AND CP JP JR CALL IN OUT EX BIT SET RLC".split()
    OPERANDS = ("A B C D E H L I R F AF AF' BC DE HL SP IX IY IXH IXL IYH IYL (HL) (BC) (DE) (SP) (C) (IX) (IY) "
                "(IX+1) (IY-2) (IX+300) 0 1 7 9 38h (5) (1234h) 1234h NZ Z NC PO PE P M [HL] [5] (1)+2").split()
    NUMBERS = ["0", "1", "2", "5", "7", "8", "0FFh", "100h", "1234h", "$10", "#20", "%101", "&HFF", "&X11",
               "&O17", "17o", "101b", "0FFFFh", "'A'", '"B"', "'AB'", "$"]
    OPERATORS = ("+ - * / % & | = != < > <= >= && || mod and or xor eq ne lt ge").split()
    ARGUMENTS = ["1", "af'", "'a,b'", '"a\\",b"', "(1)", "[3]", "hl", "", "'it''s'", "a;b", "x##y", "$",
                 "0FFh", '"\\\\"', "((1))", " 5 ", "-1", "'", '"', "<1,2>", "a b"]
    LABELS = ["la", "lb", "lc", "_l", "_m"]

    def __init__(self, seed):
        self.r = random.Random(seed)
        self.pick = self.r.choice
        self.labels = 0

    def make(self, kind, count):
        if kind == "ins":                       # no repeated ones: a sample of all of them
            every = [f" {m}\n" for m in self.MNEMONICS]
            every += [f" {m} {a}\n" for m in self.MNEMONICS for a in self.OPERANDS]
            every += [f" {m} {a},{b}\n" for m in self.TWO_OPERANDS for a in self.OPERANDS for b in self.OPERANDS]
            return self.r.sample(every, min(count, len(every)))
        return [getattr(self, kind)() for _ in range(count)]

    def value(self, depth=0):
        """A random expression."""
        r = self.r.random()
        if depth > 3 or r < .35:
            return self.pick([self.pick(self.NUMBERS), self.pick(self.NUMBERS), "k1", "k2", "fwd",
                              "undef" if self.r.random() < .05 else "k1"])
        if r < .4:
            return f"{self.value(depth + 1)}{self.pick([' shl ', ' shr ', '<<', '>>'])} {self.r.randint(0, 17)}"
        if r < .7:
            op = self.pick(self.OPERATORS)
            blank = " " if op.isalpha() else self.pick(["", " "])
            return f"{self.value(depth + 1)}{blank}{op} {self.value(depth + 1)}"
        if r < .85:
            return f"({self.value(depth + 1)})"
        if r < .95:
            return self.pick(["-", "+", "not ", "~", "!", "high ", "low "]) + self.value(depth + 1)
        if r < .97:
            return f"{self.value(depth + 1)} ? {self.value(depth + 1)} : {self.value(depth + 1)}"
        return self.pick(["defined k1", "defined zz", "nul", "nul k1"])

    def expr(self):
        start = self.pick([" dw ", " db ", " ld hl,", " ld a,", " ld (ix+1),", " defs "])
        return f"k1 equ 3\nk2 equ 0FFF0h\n org 100h\n{start}{self.value()}\nfwd: nop\n"

    def num(self):
        text = self.pick(["", "$", "#", "&", "%", "&H", "&X", "&O", "0x", "0X"])
        text += "".join(self.pick("01789abcdefhoqx$" if self.r.random() < .7 else "01$")
                        for _ in range(self.r.randint(1, 5)))
        text += self.pick(["", "", "h", "H", "o", "q", "b", "d", "B"])
        return self.pick([" dw ", " db 1+", " dw 1,"]) + text + "\n"

    def lex(self):
        chars = "0123456789abcdefhoqxABFHXOQ$#%&'\"\\ ;_.?@+-*(),![]:|~<>="
        text = "".join(self.pick(chars) for _ in range(self.r.randint(1, 7)))
        return self.pick([" db ", " dw ", " ld a,", "", "lbl ", "lbl: "]) + text + "\n"

    def macarg(self):
        lines = [" db p1", " dw p2", " ld a,p1", " ex af,p1", " db 'p1',p2", ' db "p1",p2', "x##p1: db p2",
                 " db p1##p2", " ld hl,p1p2", " if nul p1\n db 1\n else\n db 2\n endif", " db 0p1h", " db $p2",
                 " ld a,p1 ; p2", " db p$1", " db p1$", " db 7&p1", " m2 p1,p2"]
        body = "\n".join(self.pick(lines) for _ in range(self.r.randint(1, 2)))
        args = ",".join(self.pick(self.ARGUMENTS) for _ in range(self.r.randint(0, 3)))
        return ("m2 macro q1,q2\n db q2\n db q1\n endm\n"
                f"mq macro p1,p2\n{body}\n endm\n mq {args}\n db 0AAh\n")

    def struct(self):
        # an EQU of a later label (Pasmo then needs 3 passes) or an IFDEF of one, not both
        self.later_equ = self.r.random() < .5
        out = ["k1 equ 1", "k2 equ 2", "v defl 3"]
        if self.r.random() < .95:
            out += ["m1 macro p1,p2", " db p1", " endm", "m2 macro p1", " dw p1", " endm"]
        out += self.block(0) + self.block(0)
        out += [f"{x}: nop" for x in self.LABELS if self.r.random() < .97] + ["v defl 9"]
        return "\n".join(out) + "\n"

    def new_label(self):
        """A label for a line: mostly a new one, sometimes one that is defined twice."""
        self.labels += 1
        return self.pick(self.LABELS) if self.r.random() < .02 else f"q{self.labels}"

    def value_now(self, in_macro):
        """A value for IF, DS, ORG: it must be defined above, so mostly no label."""
        if self.r.random() < .05:
            return self.pick(self.LABELS)
        return self.pick(["0", "1", "2", "7", "k1", "k2", "v", "k1-1", "k2=2", "$ and 3",
                          "p1" if in_macro else "3"])

    def small_value(self, in_macro):
        some = self.pick(self.LABELS + ["k1", "v"])
        return self.pick([self.pick(self.NUMBERS), some, some + "+1", "k1", "p1" if in_macro else "k2",
                          "p2" if in_macro else "2"])

    def block(self, depth, in_macro=False):
        """1-5 lines, some of them with a nested block."""
        out, pick, chance = [], self.pick, self.r.random
        repeated = depth > 0                    # a label in REPT or a macro is defined twice
        for _ in range(self.r.randint(1, 5)):
            label = pick(["", "", "", self.new_label() + ": ", self.new_label() + " ", "10 "])
            if repeated and chance() < .8:
                label = ""
            r = chance()
            if r < .35:
                out.append(label + pick([" db ", " dw ", " ld hl,", " jp ", " ld a,", " defm 'ab', ",
                                         " db ?,"]) + self.small_value(in_macro))
            elif r < .42:
                out.append(pick([" jr $", " jr $+2", " djnz " + pick(self.LABELS),
                                 label + " ds " + self.value_now(in_macro)]))
            elif r < .5:
                name = "v defl " if repeated else pick([self.new_label() + " equ ", "v defl "])
                later = self.later_equ and "equ" in name and chance() < .5
                out.append(name + (pick(self.LABELS) if later else pick(["0", "2", "k1", "k2+1", "$", "v"])))
            elif r < .55:
                out.append(" org " + pick(["$+3", "$+k1", "$+" + self.value_now(in_macro)]))
            elif r < .65 and depth < 4:
                some = pick(["k1", "nolabel"] if self.later_equ else self.LABELS + ["k1", "nolabel"])
                out.append(pick([" if " + self.value_now(in_macro), f" ifdef {some}", f" ifndef {some}",
                                 f" if defined {some}"]))
                out += self.block(depth + 1, in_macro)
                if chance() < .5:
                    out += [" else"] + self.block(depth + 1, in_macro)
                if chance() < .995:
                    out.append(" endif")
            elif r < .72 and depth < 4:
                if ":" in label:                # documented: "x: REPT" in another block
                    label = ""
                out.append(label + " rept " + pick(["0", "1", "2", "3", "2,cnt", "3,cnt,5", "2,cnt,1,2"]))
                out += self.block(depth + 1, in_macro) + pick([[" db cnt"], [], []]) + [" endm"]
            elif r < .78 and depth < 4:
                out.append(" irp x1," + pick(["1", "1,2", "'a',\"b,c\"", "k1,(1),3", ",", "1,,2"]))
                out += [" db x1"] + self.block(depth + 1, in_macro) + [" endm"]
            elif r < .86 and depth < 3:
                name = pick(["m1", "m2"])
                out.append(pick([f"{name} macro p1,p2", f" macro {name},p1,p2",
                                 f"{name}: macro p1" if depth == 0 else f"{name} macro p1"]))
                out += self.block(depth + 1, True)
                out += pick([[], [" exitm"], [" .shift", " db p1"], [" local la"]]) + [" endm"]
            elif r < .93:
                if in_macro and chance() < .98:     # a macro that calls itself is slow
                    continue
                out.append(label + pick([" m1", " m2", " m1 1", " m1 1,2", " m2 k1, 'x'", " m2 (1),2,3",
                                         " m1 <1,2>", ' m1 "a,b",1', " m1 (1),3"]))
            elif r < .97 and depth < 4:
                out += [pick(["", " "]) + " proc"] + pick([[], [" local la"], [" local la,_l"]])
                out += self.block(depth + 1, in_macro) + [" endp"]
            else:
                out.append(pick([" public la", " .warning a", " .z80", " nop", " nop"]))
                if chance() < .2:
                    out.append(pick([" end", " end 5", " end la"] + [" exitm", " local lb"] * (depth > 0)))
        return out


KINDS = ["ins", "expr", "num", "lex", "macarg", "struct"]


# --- The real Pasmo ---------------------------------------------------------------------
def worker(exe, options):
    """In WSL / Linux: the sources as a JSON list on stdin, on stdout a list of
    [exit code, code, symbols, messages] (code and symbols in hex, null = no file)."""
    cases = json.load(sys.stdin)
    exe = os.path.expanduser(exe or f"{BUILD}/pasmo-0.5.5/pasmo")
    if not os.path.exists(exe):
        build(os.path.expanduser(BUILD))

    def read(path):
        return path.read_bytes().hex() if path.exists() else None

    with tempfile.TemporaryDirectory() as tmp:
        def one(i):
            src, code, sym = (Path(tmp, f"{i}.{ext}") for ext in ("asm", "bin", "sym"))
            src.write_bytes(cases[i].encode("latin-1"))
            try:
                p = subprocess.run([exe, *options, src.name, code.name, sym.name], cwd=tmp,
                                   capture_output=True, timeout=5)
                lines = p.stderr.decode("latin-1").splitlines()
                errors = [x[7:] for x in lines if x.startswith("ERROR: ") and "expanding macro" not in x]
                errors = errors or lines[-1:] or [""]
                return [p.returncode, read(code), read(sym), errors[0][:200]]
            except subprocess.TimeoutExpired:
                return [99, None, None, "timeout"]
        with ThreadPoolExecutor(4) as pool:
            json.dump(list(pool.map(one, range(len(cases)))), sys.stdout)


def build(folder):
    """Unpack and build Pasmo 0.5.5 in the Linux file system (/mnt/c is slow and changes the
    file times, then make wants autoconf)."""
    print(f"building Pasmo 0.5.5 in {folder} ...", file=sys.stderr, flush=True)
    shutil.rmtree(folder, ignore_errors=True)
    os.makedirs(folder)
    script = f'tar xzf "{SOURCES}" && cd pasmo-0.5.5 && ./configure && make pasmo'
    p = subprocess.run(["sh", "-c", script], cwd=folder, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if p.returncode:
        sys.exit("fuzz_pasmo: the build of Pasmo failed:\n" + p.stdout.decode("utf-8", "replace")[-1500:])


def run_pasmo(cases, exe, options):
    """The results of worker for all the cases."""
    script = Path(__file__).resolve()
    if os.name == "nt":
        cmd = ["wsl"] + (["-d", os.environ["PASMO_WSL_DIST"]] if "PASMO_WSL_DIST" in os.environ else [])
        cmd += ["--", "python3", f"/mnt/{script.drive[0].lower()}{script.as_posix()[2:]}"]
    else:
        cmd = [sys.executable, str(script)]
    cmd += ["--worker"] + (["--pasmo", exe] if exe else []) + ["--", *options]
    p = subprocess.run(cmd, input=json.dumps(cases).encode("ascii"), stdout=subprocess.PIPE)
    if p.returncode:
        sys.exit("fuzz_pasmo: Pasmo can not run (WSL with python3, g++ and make is needed; "
                 "--no-pasmo works without it)")
    return json.loads(p.stdout)


# --- pypasmo and the comparison ---------------------------------------------------------
def run_pypasmo(source, options):
    """[exit code, code, symbols, messages] as from worker; the exit code 2 is a CRASH."""
    if str(ROOT) not in sys.path:               # pypasmo from this folder, not an installed one
        sys.path.insert(0, str(ROOT))
    import pypasmo
    try:
        asm = pypasmo.Assembler(pasmo_syntax=True, nocase="--nocase" in options, alocal="--alocal" in options,
                                bracket="--bracket" in options)
        asm.assemble("fuzz.asm", text=source)
        return [0, pypasmo.output_bytes(asm, "bin", "x").hex(), pypasmo.symbol_text(asm).encode("latin-1").hex(), ""]
    except pypasmo.AsmError as e:
        return [1, None, None, str(e)]
    except Exception as e:                      # anything else is a bug of pypasmo
        return [2, None, None, repr(e)]


def run_both(cases, exe, options, only_mine=False):
    """[(result of Pasmo or None, result of pypasmo)]: both at the same time, pypasmo in up to
    4 processes."""
    with ThreadPoolExecutor(1) as thread, ProcessPoolExecutor(min(4, os.cpu_count() or 1)) as pool:
        mine = pool.map(run_pypasmo, cases, repeat(options), chunksize=50)
        pasmo = repeat(None) if only_mine else thread.submit(run_pasmo, cases, exe, options).result()
        return list(zip(pasmo, mine))


def compare(source, pasmo, mine):
    """(result, group): the group joins the cases that have the same cause."""
    if mine[0] == 2:
        return "CRASH", re.sub(r"\d+", "N", mine[3])[:100]
    if pasmo is None:
        return "error" if mine[0] else "assembled", ""
    if pasmo[0] and mine[0]:
        return "both error", ""
    if pasmo[0]:
        what, message = ONLY_PASMO, re.sub(r" on line \d+.*", "", pasmo[3])
    elif mine[0]:
        what, message = ONLY_PYPASMO, mine[3].split("\n")[0].split(": ", 1)[-1]
    elif pasmo[1] != mine[1]:
        if (pasmo[1], mine[1], pasmo[2]) == ("0000", "", mine[2]):
            return "documented", "a source without code (Pasmo writes 2 zero bytes)"
        if pasmo[1] == "" and len(mine[1]) == 2 * 0x10000:
            return "documented", "64 KB of code (Pasmo writes an empty file)"
        what, message = OTHER_CODE, ""
    elif pasmo[2] != mine[2]:
        what, message = OTHER_SYMBOLS, ""
    else:
        return "same", ""
    for known_what, known_message, known_source, reason in KNOWN:
        if known_what == what and re.search(known_message, message, re.I) and re.search(known_source, source, re.I | re.M):
            return "documented", reason
    return "UNEXPLAINED", what + (": " + re.sub(r"\d+", "N", message) if message else "")


def shrink(found, exe, options):
    """found: [(source, group)]. Leave out parts of each source, first a half of the lines, then
    smaller parts, as long as the group stays. All the attempts of a round run in one call."""
    found = [[source, group, max(1, source.count("\n") // 2)] for source, group in found]
    while True:
        tries = []
        for n, (source, group, step) in enumerate(found):
            lines = source.splitlines(True)
            tries += [(n, "".join(lines[:i] + lines[i + step:])) for i in range(0, len(lines), step)]
        tries = [(n, s) for n, s in tries if s]
        results = run_both([s for n, s in tries], exe, options) if tries else []
        shorter = set()
        for (n, source), both in zip(tries, results):
            if n not in shorter and compare(source, *both)[1] == found[n][1]:
                found[n][0] = source
                shorter.add(n)
        for n, item in enumerate(found):
            if n not in shorter:
                item[2] //= 2                   # 1 -> 0: finished
        found, done = [f for f in found if f[2]], [f for f in found if not f[2]]
        yield from ((source, group) for source, group, step in done)
        if not found:
            return


def short(code):
    return code[:60] + ("..." if len(code) > 60 else "")


def main():
    argv = sys.argv[1:]
    options = argv[argv.index("--") + 1:] if "--" in argv else []
    argv = argv[:argv.index("--")] if "--" in argv else argv
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("kind", nargs="*", metavar="KIND")
    ap.add_argument("--count", type=int, default=1000)
    ap.add_argument("--seed", type=int, default=random.randrange(100000))
    ap.add_argument("--show", type=int, default=2)
    ap.add_argument("--file")
    ap.add_argument("--pasmo", default="")
    for name in ("--known", "--shrink", "--no-pasmo", "--worker"):
        ap.add_argument(name, action="store_true")
    args = ap.parse_args(argv)
    if args.worker:
        return worker(args.pasmo, options)
    if set(options) - {"--nocase", "--alocal", "--bracket"}:
        ap.error("after -- only --nocase, --alocal, --bracket")
    if set(args.kind) - set(KINDS):
        ap.error(f"unknown KIND, use: {' '.join(KINDS)}")
    sys.stdout.reconfigure(errors="replace")

    if args.file:
        text = Path(args.file).read_text(encoding="latin-1")
        cases = [("file", s) for s in re.split(r"(?m)^----+\n", text) if s]
    else:
        # one generator for each kind, so a kind gives the same sources alone and with others
        cases = [(k, s) for k in args.kind or KINDS for s in Sources(f"{k}{args.seed}").make(k, args.count)]
        print(f"seed {args.seed}, {len(cases)} sources")
    results = run_both([s for kind, s in cases], args.pasmo, options, args.no_pasmo)

    totals = collections.defaultdict(collections.Counter)
    groups = collections.defaultdict(list)
    for (kind, source), (pasmo, mine) in zip(cases, results):
        result, group = compare(source, pasmo, mine)
        totals[kind][result] += 1
        groups[result, group].append((source, pasmo, mine))
    for kind, counts in totals.items():
        print(f"{kind:8}", ", ".join(f"{n} {result}" for result, n in sorted(counts.items())))

    bad = 0
    for (result, group), found in sorted(groups.items(), key=lambda x: (x[0][0], -len(x[1]))):
        if result in ("same", "both error", "assembled", "error") or result == "documented" and not args.known:
            continue
        bad += result != "documented"
        print(f"\n{result}, {len(found)}x: {group}")
        found.sort(key=lambda x: len(x[0]))
        for source, pasmo, mine in found[:args.show]:
            print("   ", repr(source))
            for name, r in (("Pasmo", pasmo), ("pypasmo", mine)):
                if r:
                    print(f"        {name:8}", r[3].strip().split("\n")[0][:110] if r[0] else short(r[1] or ""))
    if args.shrink and not args.no_pasmo:
        worst = [(f[0][0], g) for (result, g), f in groups.items() if result == "UNEXPLAINED"]
        if worst:
            print("\nshorter sources with the same difference:")
        for source, group in shrink(worst, args.pasmo, options):
            print(f"    {group}\n        {source!r}")
    print("\n" + (f"{bad} groups to look at" if bad else "nothing unexplained"))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
