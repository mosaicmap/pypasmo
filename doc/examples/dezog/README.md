# Debugging with DeZog: an example project

A ready project for [Visual Studio Code](https://code.visualstudio.com/) with the extension
**DeZog**: pypasmo assembles the program, DeZog runs it in its own ZX Spectrum simulator
and steps in the `.asm` source. No emulator is needed.

| File | What it is |
|---|---|
| `hello48.asm` | ZX Spectrum 48K: a text and a flashing border; a log message, an assertion and a watch point for DeZog |
| `hello128.asm` | ZX Spectrum 128K: two routines at the same address C000h in the banks 1 and 3 |
| `.vscode/tasks.json` | runs pypasmo (`run_pypasmo.py` three folders up, so no installation is needed) |
| `.vscode/launch.json` | starts DeZog with the snapshot and the `.sld` file |

## Try it

1. Install the extension DeZog (Extensions, search "DeZog").
2. File -> Open Folder: open this folder (`doc/examples/dezog`), not the whole pypasmo.
3. Open `hello48.asm` and click left of the line number of `ld hl,text`: a breakpoint.
4. In the Run and Debug pane choose `DeZog: hello48 (ZX Spectrum 48K)` and press **F5**.
   pypasmo makes `hello48.sna` and `hello48.sld`, DeZog stops at `start`.
5. **F5** runs to the breakpoint, **F10** steps over, **F11** steps into a `CALL`.
   The screen of the Spectrum is in its own tab. The program also stops at the watch point
   (the comment on the line `text:`) when it is on in the BREAKPOINTS pane.
6. For `hello128` choose the other configuration, put breakpoints at `hello1` and `hello3`.

After a change of the source press **Ctrl+Shift+F5**: it is assembled again. An error of
pypasmo is shown in the PROBLEMS pane.

## Your own project

Copy the folder and change the file names in the two `.json` files. Outside the pypasmo
folder also change the path to `run_pypasmo.py` in `tasks.json`, or with pypasmo installed
use `"command": "pypasmo"` (also in `"linux"` and `"osx"`) and leave the first argument out.

More: [Debugging with DeZog](../../debugging.md).
