#!/usr/bin/env python3
r"""Tape files as sound and back: .tap, .tzx, .pzx, .cdt -> .wav and .wav -> .tap, .tzx, .pzx.

The .wav can be played into the EAR socket of a real machine (from a computer, a phone or
a recorder); the other direction makes a tape file from a recorded cassette.

usage: python tools/tape2wav.py IN [OUT] [options]
    IN              .tap, .tzx, .pzx (ZX Spectrum) or .cdt (Amstrad CPC): makes a .wav
                    .wav: makes a tape file, OUT is needed then
    OUT             default: IN with the extension .wav. An existing file is overwritten.
    --rate N        samples per second of the .wav made (11025 to 192000, default 44100)
    --force         .wav -> tape: write also the blocks with a wrong checksum
    --pulses        .wav -> .pzx, .tzx: every pulse as it is, for turbo loaders (see below)

Examples:
    python tools/tape2wav.py hello.tzx
    python tools/tape2wav.py cassette.wav game.tap
    python tools/tape2wav.py cassette.wav game.pzx --pulses

The two directions are not equal:
- To .wav: every pulse is given by the tape file, so turbo loaders and protections work
  too. "Stop the tape" becomes 3 s of silence.
- From .wav there are two ways:
  - Normally only blocks as the ROM of the ZX Spectrum saves them (SAVE, and all that
    pypasmo writes for the Spectrum). The result is clean and small, and the checksums tell
    whether it is right. Turbo blocks are left out, with a warning.
  - With --pulses (early version) the lengths of all pulses are written as they are, without
    looking for blocks. This works for turbo loaders, protections and other machines, but
    the faults of the recording stay in it, nothing can be checked, and a file for a 48K game
    has 1 to 3 MB. The .pzx is more exact, .tzx is known by more programs.
  The .wav has to be uncompressed (PCM, 8 to 32 bits); convert an .mp3 first, best is a
  direct recording at 44100 Hz or more.

Playing: volume near the maximum, no sound effects or equalizer. If it does not load, try
another volume first.

The exit code is 1 after an error or when a block has a wrong checksum.
"""
import re
import struct
import sys
import wave
import zlib
from array import array
from itertools import groupby
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from pypasmo.cli import tape as tape_format  # noqa: E402  (.tap data -> .tzx, .pzx)
from pypasmo.common import AsmError, split_tap  # noqa: E402
from pypasmo.out_spectrum import TZX_HEAD, pzx_chunk  # noqa: E402

CLOCK = 3500000                 # T-states per second; .tzx, .cdt and .pzx all count in them
MS = CLOCK // 1000
LOW, SILENCE, HIGH = b"\x20", b"\x80", b"\xE0"          # 8 bit samples, 80h = zero
STOP_MS = 3000                  # silence for "stop the tape"
MAX_TIME = 2 * 3600 * CLOCK     # 2 hours: longer only when the file is damaged
# the ROM loader (T-states): pilot pulses, 2 sync pulses, then 2 equal pulses for each bit
PILOT, SYNC1, SYNC2, ZERO, ONE = 2168, 667, 735, 855, 1710
PILOT_HEADER, PILOT_DATA = 8063, 3223                   # numbers of pilot pulses


# --- tape file -> sound -------------------------------------------------------------------
class Sound:
    """Builds the samples from pulses. A pulse is a time with one level; `level` is the
    level of the next pulse, it changes after each one."""

    def __init__(self, rate):
        self.rate = rate
        self.time = 0           # T-states since the start: the samples are counted from it,
        self.out = bytearray()  # so the rounding of the pulses does not add up
        self.level = 0
        self.silent = True

    def add(self, sample, length):
        self.time += length
        if self.time > MAX_TIME:
            raise AsmError("the sound would be longer than 2 hours, the file is damaged")
        self.out += sample * (self.time * self.rate // CLOCK - len(self.out))

    def pulse(self, length):
        self.add(HIGH if self.level else LOW, length)
        self.level ^= 1
        self.silent = False

    def bits(self, data, zero, one, last_bits=8):
        """Data bits from the highest; zero, one = the pulses of a bit."""
        for bit in each_bit(data, last_bits):
            for length in one if bit else zero:
                self.pulse(length)

    def pause(self, ms):
        if ms:
            self.silence(ms * MS)

    def silence(self, length):
        """Silence. It starts with 1 ms of the next level: without that edge the last pulse
        would have no end (the .tzx specification asks for it)."""
        if not self.silent:
            self.add(HIGH if self.level else LOW, MS)
            length -= MS
        self.add(SILENCE, length)
        self.level, self.silent = 0, True

    def rom_block(self, data, pause):
        """A block as the ROM saves it; data = flag, bytes, checksum."""
        for _ in range(PILOT_HEADER if data[:1] < b"\x80" else PILOT_DATA):
            self.pulse(PILOT)
        self.pulse(SYNC1)
        self.pulse(SYNC2)
        self.bits(data, (ZERO, ZERO), (ONE, ONE))
        self.pause(pause)


def each_bit(data, last_bits=8):
    """The bits of data from the highest. Only last_bits bits of the last byte are used (1 to
    8, a wrong number is taken as 8)."""
    if not 1 <= last_bits <= 8:
        last_bits = 8
    for n in range(len(data) * 8 - (8 - last_bits)):
        yield data[n >> 3] >> (7 - (n & 7)) & 1


class Reader:
    """Reads numbers (lowest byte first) and bytes from a tape file."""

    def __init__(self, data, pos=0):
        self.data, self.pos = data, pos

    def more(self):
        return self.pos < len(self.data)

    def bytes(self, count):
        part = self.data[self.pos:self.pos + count]
        if len(part) < count:
            raise AsmError("the file ends in the middle of a block")
        self.pos += count
        return part

    def num(self, size):
        return int.from_bytes(self.bytes(size), "little")

    def words(self, count):
        return struct.unpack(f"<{count}H", self.bytes(2 * count))


def play_tap(data, sound):
    """A wrong checksum is only a warning: the block is played as it is, like in a .tzx."""
    pos = 0
    for block in split_tap(data, "the input", checksums=False):
        if not checksum_ok(block):
            print(f"warning: the block at offset {pos} has a wrong checksum", file=sys.stderr)
        sound.rom_block(block, 1000)
        pos += 2 + len(block)


# the .tzx blocks: (bytes before the data, where in them the length of the data is, its
# size in bytes, bytes in one unit of it)
TZX_BLOCKS = {
    0x10: (4, 2, 2, 1), 0x11: (18, 15, 3, 1), 0x12: (4, 0, 0, 0), 0x13: (1, 0, 1, 2),
    0x14: (10, 7, 3, 1), 0x15: (8, 5, 3, 1), 0x18: (4, 0, 4, 1), 0x19: (4, 0, 4, 1),
    0x20: (2, 0, 0, 0), 0x21: (1, 0, 1, 1), 0x22: (0, 0, 0, 0), 0x23: (2, 0, 0, 0),
    0x24: (2, 0, 0, 0), 0x25: (0, 0, 0, 0), 0x26: (2, 0, 2, 2), 0x27: (0, 0, 0, 0),
    0x28: (2, 0, 2, 1), 0x2A: (4, 0, 4, 1), 0x2B: (4, 0, 4, 1), 0x30: (1, 0, 1, 1),
    0x31: (2, 1, 1, 1), 0x32: (2, 0, 2, 1), 0x33: (1, 0, 1, 3), 0x34: (8, 0, 0, 0),
    0x35: (20, 16, 4, 1), 0x40: (4, 1, 3, 1), 0x5A: (9, 0, 0, 0)}
MAX_JUMPS = 10000               # more jumps than this: the tape would never end


def tzx_blocks(data):
    """[(kind, bytes of the block), ...] of a .tzx or .cdt file."""
    if data[:8] != b"ZXTape!\x1A":
        raise AsmError("not a .tzx or .cdt file")
    r, blocks = Reader(data, 10), []
    while r.more():
        kind = r.num(1)
        if kind not in TZX_BLOCKS:
            raise AsmError(f"the .tzx block {kind:02X}h is not supported")
        size, where, width, unit = TZX_BLOCKS[kind]
        head = r.bytes(size)
        count = int.from_bytes(head[where:where + width], "little")
        blocks.append((kind, head + r.bytes(count * unit)))
    return blocks


def play_tzx(data, sound):
    """.tzx and .cdt, the blocks of the specification 1.20."""
    blocks = tzx_blocks(data)
    pos, jumps = 0, 0
    loop, repeat = 0, 0                         # loop: the first block in it
    calls, back = [], 0                         # call sequence: blocks to call, where it is

    def target(start, offset):
        """The block at the relative offset (signed 16 bits) from the block start."""
        nonlocal jumps
        jumps += 1
        new = start + (offset ^ 0x8000) - 0x8000
        if offset == 0 or not 0 <= new <= len(blocks) or jumps > MAX_JUMPS:
            raise AsmError("wrong jump or call in the .tzx file")
        return new

    while pos < len(blocks):
        kind, r = blocks[pos][0], Reader(blocks[pos][1])
        pos += 1
        if kind == 0x10:                        # standard speed data
            pause, size = r.words(2)
            sound.rom_block(r.bytes(size), pause)
        elif kind == 0x11:                      # turbo speed data
            pilot, sync1, sync2, zero, one, count = r.words(6)
            last_bits, pause, size = r.num(1), r.num(2), r.num(3)
            for length in [pilot] * count + [sync1, sync2]:
                sound.pulse(length)
            sound.bits(r.bytes(size), (zero, zero), (one, one), last_bits)
            sound.pause(pause)
        elif kind == 0x12:                      # pure tone
            length, count = r.words(2)
            for _ in range(count):
                sound.pulse(length)
        elif kind == 0x13:                      # pulses of various lengths
            for length in r.words(r.num(1)):
                sound.pulse(length)
        elif kind == 0x14:                      # pure data
            zero, one = r.words(2)
            last_bits, pause, size = r.num(1), r.num(2), r.num(3)
            sound.bits(r.bytes(size), (zero, zero), (one, one), last_bits)
            sound.pause(pause)
        elif kind == 0x15:                      # direct recording: a bit is a level
            length, pause = r.words(2)
            last_bits, size = r.num(1), r.num(3)
            for bit in each_bit(r.bytes(size), last_bits):
                sound.level = bit
                sound.pulse(length)
            sound.pause(pause)
        elif kind == 0x18:                      # CSW recording
            play_csw(r, sound)
        elif kind == 0x19:                      # generalized data
            play_generalized(r, sound)
        elif kind == 0x20:                      # pause, 0 = stop the tape
            sound.pause(r.num(2) or STOP_MS)
        elif kind == 0x23:                      # jump
            pos = target(pos - 1, r.num(2))
        elif kind == 0x24:                      # loop start and end
            repeat, loop = r.num(2), pos
        elif kind == 0x25:
            repeat -= 1
            if repeat > 0:
                pos = loop
        elif kind == 0x26:                      # call several blocks one after another
            calls, back = list(r.words(r.num(2))), pos
            if calls:
                pos = target(back - 1, calls.pop(0))
            else:
                back = 0
        elif kind == 0x27:                      # return: the next call, or after the block 26h
            if calls:
                pos = target(back - 1, calls.pop(0))
            elif back:
                pos, back = back, 0
        elif kind == 0x2A:                      # stop the tape in 48K mode
            sound.pause(STOP_MS)
        elif kind == 0x2B:                      # set the level
            r.num(4)
            sound.level = r.num(1) & 1
        # the others have no sound: groups, texts, information


def play_csw(r, sound):
    """The .tzx block 18h: the lengths of the pulses in samples, a byte each (0 = the
    length is in the next 4 bytes), perhaps compressed by zlib."""
    r.num(4)
    pause, rate, compression = r.num(2), r.num(3), r.num(1)
    r.num(4)                                    # the number of pulses, not needed
    data = r.bytes(len(r.data) - r.pos)
    if compression == 2:
        try:
            data = zlib.decompress(data)
        except zlib.error as e:
            raise AsmError(f"wrong data in the .tzx block 18h ({e})") from None
    if compression not in (1, 2) or not rate:
        raise AsmError("wrong header of the .tzx block 18h")
    r, samples, time = Reader(data), 0, 0
    while r.more():
        samples += r.num(1) or r.num(4)
        end = samples * CLOCK // rate           # from the start, so the rounding does not add up
        sound.pulse(end - time)
        time = end
    sound.pause(pause)


def play_generalized(r, sound):
    """The .tzx block 19h: tables of symbols (each a few pulses), then the pilot tone as
    symbols with numbers of repeats and the data as symbols of 1 or more bits."""
    r.num(4)
    pause = r.num(2)
    pilots, pilot_pulses, pilot_symbols = r.num(4), r.num(1), r.num(1) or 256
    count, data_pulses, data_symbols = r.num(4), r.num(1), r.num(1) or 256

    def table(symbols, pulses):
        return [(r.num(1) & 3, r.words(pulses)) for _ in range(symbols)]

    def play(symbol):
        edge, lengths = symbol                  # how the first pulse starts: 0 = an edge,
        if edge == 1:                           # 1 = no edge, 2 = low, 3 = high
            sound.level ^= 1
        elif edge:
            sound.level = edge - 2
        for length in lengths:
            if not length:                      # shorter symbols end with 0
                break
            sound.pulse(length)

    try:
        if pilots:
            symbols = table(pilot_symbols, pilot_pulses)
            for _ in range(pilots):
                symbol = symbols[r.num(1)]
                for _ in range(r.num(2)):
                    play(symbol)
        if count:
            symbols = table(data_symbols, data_pulses)
            bits = (data_symbols - 1).bit_length()
            data = r.bytes((bits * count + 7) // 8)
            for n in range(count):
                value = 0
                for k in range(n * bits, n * bits + bits):
                    value = value << 1 | data[k >> 3] >> (7 - (k & 7)) & 1
                play(symbols[value])
    except IndexError:
        raise AsmError("wrong symbol in the .tzx block 19h") from None
    sound.pause(pause)


def play_pzx(data, sound):
    """.pzx 1.0; the level is given at the start of each block."""
    if data[:4] != b"PZXT":
        raise AsmError("not a .pzx file")
    r = Reader(data)
    while r.more():
        tag = r.bytes(4)
        block = Reader(r.bytes(r.num(4)))
        if tag == b"PULS":
            sound.level = 0
            while block.more():
                count, length = 1, block.num(2)
                if length > 0x8000:             # a repeated pulse
                    count, length = length & 0x7FFF, block.num(2)
                if length >= 0x8000:            # a long pulse, 31 bits
                    length = (length & 0x7FFF) << 16 | block.num(2)
                for _ in range(count):
                    sound.pulse(length)
        elif tag == b"DATA":
            count, tail, zeros, ones = block.num(4), block.num(2), block.num(1), block.num(1)
            zero, one = block.words(zeros), block.words(ones)
            sound.level, count = count >> 31, count & 0x7FFFFFFF
            sound.bits(block.bytes((count + 7) // 8), zero, one, (count - 1) % 8 + 1)
            if tail:
                sound.pulse(tail)
        elif tag == b"PAUS":
            length = block.num(4)
            sound.level, length = length >> 31, length & 0x7FFFFFFF
            if length > MS:
                sound.silence(length)
            else:
                sound.pulse(length)
        elif tag == b"STOP":
            sound.pause(STOP_MS)
        # PZXT (texts), BRWS (a name to browse) and unknown blocks have no sound


PLAY = {".tap": play_tap, ".tzx": play_tzx, ".cdt": play_tzx, ".pzx": play_pzx}


def tape_to_samples(data, ext, rate):
    """The sound (8 bit samples) of a tape file with the extension ext; 0.5 s of silence
    before and after it."""
    sound = Sound(rate)
    sound.add(SILENCE, 500 * MS)
    PLAY[ext](data, sound)
    sound.pause(500)
    return bytes(sound.out)


# --- sound -> tape file -------------------------------------------------------------------
def read_wav(path):
    """(samples, rate): the loudest channel of the .wav as an array of 16 bit numbers."""
    try:
        with wave.open(str(path), "rb") as f:
            channels, width, rate, count = f.getparams()[:4]
            frames = f.readframes(count)
    except (wave.Error, EOFError, RuntimeError) as e:       # RuntimeError: a damaged file
        raise AsmError(f"{path}: not a .wav file with PCM sound ({e})") from None
    if not rate:
        raise AsmError(f"{path}: not a .wav file with PCM sound (0 samples per second)")
    if width == 1:
        data = array("h", [(b - 128) << 8 for b in frames])
    else:                                       # the 2 highest bytes of each sample
        frames = frames[:len(frames) // width * width]      # the file may be cut anywhere
        high = bytearray(len(frames) // width * 2)
        high[0::2], high[1::2] = frames[width - 2::width], frames[width - 1::width]
        data = array("h", bytes(high))
        if sys.byteorder == "big":
            data.byteswap()
    parts = [data[c:len(data) // channels * channels:channels] for c in range(channels)]
    return max(parts, key=lambda p: max(p, default=0) - min(p, default=0)), rate


def find_pulses(samples, rate):
    """The lengths of the pulses (in samples, with fractions), that is the distances between
    the places where the sound crosses its middle. The first one is low.

    The middle and the volume are measured again every 5 ms (about 8 pilot pulses), so
    hum, a shifted zero and a changing volume do not matter. The sound has to go past the
    middle by 1/8 of its height, which leaves noise out. Parts with less than 1/10 of the
    volume are silence: no pulses. A part with silence and only a piece of a pulse would have
    a wrong middle; it is lower than the part next to it, so it takes the middle from there."""
    window = max(rate // 200, 1)
    parts = [samples[k:k + window] for k in range(0, len(samples), window)]
    limits = [(min(part), max(part)) for part in parts]
    heights = sorted((top - bottom for bottom, top in limits), reverse=True)
    # the volume: not the very loudest places, they may be clicks
    quiet = heights[min(5, len(heights) // 4)] // 10 if heights else 0
    pulses, last, high = [], 0, False
    for n, (part, (bottom, top)) in enumerate(zip(parts, limits)):
        if top - bottom <= quiet:
            continue
        near = max(limits[max(n - 1, 0):n + 2], key=lambda x: x[1] - x[0])
        if top - bottom < 0.75 * (near[1] - near[0]):
            bottom, top = near
        middle, margin = (bottom + top) // 2, (top - bottom) // 8 + 1
        up, down = middle + margin, middle - margin
        for pos, s in enumerate(part, n * window):
            if s < down if high else s > up:
                # the exact place is between this sample and the one before it
                before, limit = samples[pos - 1] if pos else 0, down if high else up
                edge = pos - (s - limit) / (s - before) if (before < limit) != (s < limit) else pos
                high = not high
                pulses.append(edge - last)
                last = edge
    pulses.append(len(samples) - last)
    return pulses


def find_blocks(pulses, rate):
    """(blocks, left): the blocks (flag, bytes, checksum) in the pulses, found as the ROM
    does it, and the number of pulses outside them that could be a signal.

    Everything is compared with the pilot tone of the same block, so the speed of the
    recorder does not matter. Two pulses are always taken together: in a recording the high
    and the low one often differ, but their sum is right.

    The ROM pilot tone is often followed by faster bits (a turbo loader). Read as ROM bits
    they would be only zeros, even with a right checksum, so such a block is left out: at
    least 80 % of the bits must have about the right length."""
    blocks, pos, run, left = [], 0, 0, 0
    nominal = PILOT * rate / CLOCK
    while pos + 1 < len(pulses):
        # the pilot tone: at least 256 pairs of pulses, at most 30 % slower or faster
        if 1.4 * nominal < pulses[pos] + pulses[pos + 1] < 2.6 * nominal:
            run += 1
            pos += 1
            continue
        if run < 256:
            left += run + (pulses[pos] < 2 * nominal)
            run, pos = 0, pos + 1
            continue
        pilot = sum(pulses[pos - 200:pos]) / 200
        tone, run = run, 0
        # pulses[pos] is the last pilot pulse or the first sync pulse
        while pos < len(pulses) and pulses[pos] > 0.6 * pilot:
            pos += 1
        pos += 2
        # a bit: 2 * 855 or 2 * 1710 T, the limit is in the middle; the end is a long pulse
        # or the next pilot tone (2 * 2168 T, the limit is again in the middle)
        zero, one = 2 * ZERO / PILOT * pilot, 2 * ONE / PILOT * pilot
        limit, longest, end = (zero + one) / 2, 1.25 * pilot, one / 2 + pilot
        start, bits, good = pos, [], 0
        while pos < len(pulses) and pulses[pos] < longest:
            last = pos + 1 == len(pulses) or pulses[pos + 1] >= longest
            both = 2 * pulses[pos] if last else pulses[pos] + pulses[pos + 1]
            if both > end:
                break
            bits.append("1" if both > limit else "0")
            good += abs(both - (one if both > limit else zero)) < 0.2 * pilot
            pos += 1 if last else 2
            if last:                            # the end of the last pulse was not recorded
                break
        text = "".join(bits)
        block = bytes(int(text[k:k + 8], 2) for k in range(0, len(text) - 7, 8))
        if 2 <= len(block) <= 0xFFFF and good >= 0.8 * len(bits):
            blocks.append(cut_block(block, blocks[-1] if blocks else b""))
        else:                                   # a pilot tone, but not a block of the ROM
            left += tone + pos - start
    return blocks, left


LONG = 0xFFFF                   # a longer pulse (18.7 ms) is a pause
MAX_PAUS = 0x7FFFFFFF           # the longest .pzx block PAUS (31 bits, 613 s)


def pulses_to_tstates(pulses, rate):
    """Whole T-states, rounded from the start of the tape, so the error does not add up.
    The silence at the end is only 1 ms: it has to end the last pulse, nothing more."""
    out, samples, time = [], 0, 0
    for length in pulses:
        samples += length
        end = round(samples * CLOCK / rate)
        out.append(end - time)
        time = end
    if out[-1] > LONG:
        out[-1] = MS
    return out


def pulses_to_pzx(lengths):
    """.pzx: blocks PULS with the pulses between the pauses, and PAUS (with its level)."""
    out, level, part = bytearray(pzx_chunk(b"PZXT", b"\x01\x00")), 0, []

    def flush():
        data = bytearray()
        for length, same in groupby(part):
            count = len(list(same))
            while count:                        # 1 number, or 8000h + repeats and the length;
                n = min(count, 0x7FFF)          # a length from 8000h has 2 numbers
                if n > 1 or length >= 0x8000:
                    data += struct.pack("<H", 0x8000 | n)
                if length >= 0x8000:
                    data += struct.pack("<H", 0x8000 | length >> 16)
                data += struct.pack("<H", length & 0xFFFF)
                count -= n
        if part:
            out.extend(pzx_chunk(b"PULS", bytes(data)))
        part.clear()

    for length in lengths:
        if length > LONG:
            flush()
            while length:
                part_length = min(length, MAX_PAUS)
                out += pzx_chunk(b"PAUS", (level << 31 | part_length).to_bytes(4, "little"))
                length -= part_length
        else:
            if not part and level:              # a PULS block starts low
                part.append(0)
            part.append(length)
        level ^= 1
    flush()
    return bytes(out)


def pulses_to_tzx(lengths):
    """.tzx: blocks 13h (up to 255 pulses each) and pauses 20h.

    After a pause the level is always low. A low pause is therefore written shorter by its
    last 1 to 2 ms, which are a low pulse: then the next pulse is high as it has to be. A
    high pause is high for 1 ms and then low, and the low pulse after it gets the rest that
    is not a whole ms."""
    out, level, part, rest = bytearray(TZX_HEAD), 0, [], 0

    def flush():
        for k in range(0, len(part), 255):
            pulses = part[k:k + 255]
            out.extend(b"\x13" + bytes([len(pulses)]) + struct.pack(f"<{len(pulses)}H", *pulses))
        part.clear()

    for length in lengths:
        length, rest = length + rest, 0
        if length > LONG:
            flush()
            ms, rest = divmod(length, MS)
            if not level:
                ms, rest = ms - 1, rest + MS
            for k in range(0, ms, 0xFFFF):
                out += b"\x20" + min(ms - k, 0xFFFF).to_bytes(2, "little")
            if not level:
                part.append(rest)
                rest = 0
        else:
            part.append(length)
        level ^= 1
    flush()
    return bytes(out)


def checksum_ok(block):
    check = 0
    for b in block:
        check ^= b
    return check == 0


def cut_block(block, previous):
    """Leave out what noise added after the end of the block. The right length is known: a
    header has 19 bytes and gives the length of the data that follow it."""
    size = 0
    if block[0] == 0:
        size = 19
    elif len(previous) == 19 and previous[0] == 0:
        size = int.from_bytes(previous[12:14], "little") + 2
    return block[:size] if 0 < size < len(block) and checksum_ok(block[:size]) else block


def describe(block):
    if len(block) == 19 and block[0] == 0:
        kinds = {0: "Program", 1: "Number array", 2: "Character array", 3: "Bytes"}
        kind = kinds.get(block[1], "?")
        name = re.sub(r"[^ -~]", "?", block[2:12].decode("latin-1")).rstrip()
        text = f'header  {kind}: "{name}"'
    else:
        text = f"data    {len(block) - 2} bytes (flag {block[0]:02X}h)"
    return text + ("" if checksum_ok(block) else "   WRONG CHECKSUM")


# --- command line -------------------------------------------------------------------------
def to_wav(source, target, rate):
    samples = tape_to_samples(source.read_bytes(), source.suffix.lower(), rate)
    with wave.open(str(target), "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(1)
        f.setframerate(rate)
        f.writeframes(samples)
    seconds = len(samples) // rate
    print(f"{target}: {seconds // 60} min {seconds % 60} s")
    return 0


def from_wav_pulses(source, target):
    samples, rate = read_wav(source)
    lengths = pulses_to_tstates(find_pulses(samples, rate), rate)
    if len(lengths) < 2:
        raise AsmError(f"{source}: no pulses found")
    write = pulses_to_pzx if target.suffix.lower() == ".pzx" else pulses_to_tzx
    target.write_bytes(write(lengths))
    print(f"{target}: {len(lengths)} pulses, not checked")
    return 0


def from_wav(source, target, force):
    samples, rate = read_wav(source)
    blocks, left = find_blocks(find_pulses(samples, rate), rate)
    if not blocks:
        raise AsmError(f"{source}: no block of the ZX Spectrum ROM found (see --pulses)")
    for block in blocks:
        print(describe(block))
    bad = sum(not checksum_ok(block) for block in blocks)
    if bad:
        print(f"ERROR: {bad} of {len(blocks)} blocks with a wrong checksum, "
              + ("written as they are" if force else
                 f"{target} not written (a turbo loader? see --pulses, or --force)"),
              file=sys.stderr)
    if force or not bad:
        tap = b"".join(len(block).to_bytes(2, "little") + block for block in blocks)
        target.write_bytes(tape_format(target.suffix.lower()[1:], tap))
        print(f"{target}: {len(blocks)} blocks")
    if left > 1000:
        print("WARNING: a part of the sound is not a block of the ROM and was left out"
              " (a turbo loader? see --pulses)", file=sys.stderr)
    return 1 if bad else 0


def run(argv):
    files, rate, force, pulses = [], None, False, False
    args = iter(argv)
    for a in args:
        if a == "--rate":
            value = next(args, "")
            if not value.isdecimal() or not 11025 <= int(value) <= 192000:
                raise AsmError("--rate needs a number from 11025 to 192000")
            rate = int(value)
        elif a == "--force":
            force = True
        elif a == "--pulses":
            pulses = True
        elif a.startswith("-"):
            raise AsmError(f"unknown option {a}")
        else:
            files.append(Path(a))
    if len(files) not in (1, 2):
        raise AsmError("give the input file and the output file (see --help)")
    source = files[0]
    target = files[1] if len(files) == 2 else source.with_suffix(".wav")
    kinds = source.suffix.lower(), target.suffix.lower()
    if kinds[0] in PLAY and kinds[1] == ".wav":
        if force or pulses:
            raise AsmError(f"{'--pulses' if pulses else '--force'} is only for a .wav input")
        return to_wav(source, target, rate or 44100)
    if kinds[0] == ".wav" and rate:
        raise AsmError("--rate is only for a .wav output")
    if kinds[0] == ".wav" and pulses and len(files) == 2:
        if kinds[1] not in (".tzx", ".pzx"):
            raise AsmError("--pulses needs an output file .pzx or .tzx")
        return from_wav_pulses(source, target)
    if kinds[0] == ".wav" and kinds[1] in (".tap", ".tzx", ".pzx"):
        return from_wav(source, target, force)
    if kinds[0] == ".wav" and len(files) == 1:
        raise AsmError("give the output file too (.tap, .tzx or .pzx)")
    raise AsmError(f"cannot make {kinds[1] or 'a file without an extension'}"
                   f" from {kinds[0] or 'a file without an extension'} (see --help)")


def main(argv):
    if not argv or "--help" in argv or "-h" in argv:
        print(__doc__.strip())
        return 0 if argv else 2
    try:
        return run(argv)
    except (AsmError, OSError) as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
