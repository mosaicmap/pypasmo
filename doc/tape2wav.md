# Tapes as sound: tape2wav

Back to the [index](index.md).

The script [`tools/tape2wav.py`](https://github.com/mosaicmap/pypasmo/blob/master/tools/tape2wav.py)
converts tape files to sound (`.wav`) for a real machine, and a recorded cassette back to a
tape file. It is only in the
[repository](https://github.com/mosaicmap/pypasmo), not in the release files, and it needs the
`pypasmo` folder next to `tools`. It uses only the standard library of Python.

- [Example: from the source to the sound and back](#example-from-the-source-to-the-sound-and-back)
- [Playing it into a real machine](#playing-it-into-a-real-machine)
- [Turbo loaders and protected tapes](#turbo-loaders-and-protected-tapes)
- [What it can convert](#what-it-can-convert)
- [Options](#options)
- [When it does not work](#when-it-does-not-work)

## Example: from the source to the sound and back

Run the commands in the main folder of the repository.

Make a tape with a Basic loader from the example source:

```
python -m pypasmo --tap-wloader-48k --name hello tests/output_formats/zx_spectrum/hello_spectrum.asm hello.tap
```

Convert it to sound; the script prints how long it is (`hello.wav: 0 min 20 s`):

```
python tools/tape2wav.py hello.tap hello.wav
```

Convert the sound back to a tape file, here a `.tzx`:

```
python tools/tape2wav.py hello.wav copy.tzx
```

It prints the blocks that it found:

```
header  Program: "loader"
data    71 bytes (flag FFh)
header  Bytes: "hello"
data    138 bytes (flag FFh)
copy.tzx: 4 blocks
```

`copy.tzx` has the same blocks as `hello.tap`: a header and the data of the Basic loader, a
header and the data of the code.

## Playing it into a real machine

1. Connect the headphone output of the computer or phone to the EAR socket of the Spectrum.
2. Set the volume nearly to the maximum and turn off sound effects and the equalizer.
3. Type `LOAD ""` on the Spectrum, press Enter and play the `.wav`.

If it does not load, try another volume first.

## Turbo loaders and protected tapes

*(early version)*

Without an option the script knows only the blocks that the ZX Spectrum ROM saves (`SAVE`, and
the tapes of pypasmo). A turbo loader usually starts with such blocks and then loads the rest
faster. The faster blocks are left out, with a warning:

```
WARNING: a part of the sound is not a block of the ROM and was left out (a turbo loader? see --pulses)
```

With `--pulses` it writes the length of every pulse as it is, without looking for blocks. The
output is `.pzx` (more exact) or `.tzx` (known by more programs):

```
python tools/tape2wav.py cassette.wav game.pzx --pulses
```

Nothing is checked then, faults of the recording stay in the file, and it is big (a 48K game 1
to 3 MB). For normal tapes the conversion without `--pulses` is better.

## What it can convert

| From | To | What |
|---|---|---|
| `.tap`, `.tzx`, `.pzx` | `.wav` | ZX Spectrum tapes, also with turbo loaders |
| `.cdt` | `.wav` | Amstrad CPC tapes |
| `.wav` | `.tap`, `.tzx`, `.pzx` | the blocks of the ZX Spectrum ROM, with their checksums tested |
| `.wav` and `--pulses` | `.tzx`, `.pzx` | all pulses, not checked *(early version)* |

The `.wav` has to be uncompressed (PCM, 8 to 32 bits, mono or stereo; from stereo it takes the
louder channel). Convert an `.mp3` first; best is a direct recording at 44100 Hz or more.

## Options

| Option | Meaning |
|---|---|
| `--rate N` | to `.wav`: samples per second, 11025 to 192000 (default 44100) |
| `--force` | from `.wav`: write also blocks with a wrong checksum |
| `--pulses` | from `.wav`: write all pulses as they are, see [above](#turbo-loaders-and-protected-tapes) |
| `--help` | the help |

Without an output file a tape file `hello.tap` becomes `hello.wav`; from a `.wav` the output
file is always needed. An existing output file is overwritten. The exit code is 1 after an error
or when a block has a wrong checksum. (To `.wav` such a block is played as it is; for a `.tap`
with a warning.)

## When it does not work

- **`WRONG CHECKSUM` at a block:** the recording is damaged there and no file is written. Record
  the cassette again, perhaps with another volume. `--force` writes the block as it is. If all
  blocks after the first ones are wrong, it may be a protected tape: try `--pulses`.
- **`no block of the ZX Spectrum ROM found`:** a very quiet or damaged recording, a turbo loader
  from the start, or a tape of another computer. Listen to it: a standard block starts with a
  steady tone of 2 to 5 seconds.
- **`not a .wav file with PCM sound`:** save it in a sound editor as a 16 bit PCM `.wav`. Python
  3.10 and 3.11 also refuse some 24 and 32 bit files (`unknown format: 65534`).
- **The `.wav` does not load in the real machine:** first the volume, then a cable or an adapter
  (a phone with a headset socket may need one). Try `hello.wav` from the example above, it is
  short.
