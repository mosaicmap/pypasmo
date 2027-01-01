; hello_screen128.asm - pypasmo demo: a ZX Spectrum 128K tape with a loading screen
;
; TAPE_BLOCK_SCREEN and TAPE_BLOCK list the blocks of the tape in their order; the loader
; pages in the bank of each block (the bank of the label in TAPE_BLOCK):
;     python -m pypasmo --tap-wloader-128k tests/output_formats/zx_spectrum/hello_screen128.asm tests/output_formats/zx_spectrum_results/hello_screen128.tap
; In an emulator in 128K mode choose "Tape Loader" (or LOAD "" in 128 BASIC). The picture
; (colour stripes) stays during the loading and 2 seconds after it, then the program
; prints a text from bank 1 and one from bank 3.

CLS     equ 0D6Bh               ; ROM: clear the screen
CHANOPEN equ 1601h              ; ROM: open the channel in A (2 = upper screen)
BANKM   equ 5B5Ch               ; system variable: last value written to port 7FFDh
PAGING  equ 7FFDh               ; bits 0-2: RAM bank at C000h

AT      equ 16h
INK     equ 10h
END_TEXT equ 0FFh

        tape_block_screen "picture"                     ; 4000h, 6912 bytes
        tape_block "main", start, main_end - start      ; 8000h
        tape_block "level1", level1, level1_end - level1        ; bank 1
        tape_block "level3", level3, level3_end - level3        ; bank 3

        org 4000h               ; the picture; a real one: tape_block_screen "picture", "file.scr"
        ds 6144, 0Fh            ; pixels: half of each character
row     defl 0
        rept 24                 ; attributes: a colour stripe for each line
        ds 32, (row & 7) * 8 + 7 - (row & 7)
row     defl row + 1
        endm

        org 8000h               ; bank 2 (always at 8000h)
start:  ld b,100                ; 2 seconds with the picture
wait:   halt
        djnz wait
        call CLS
        ld a,2
        call CHANOPEN
        ld a,BANK_OF level1
        call page
        ld hl,level1
        call print
        ld a,BANK_OF level3
        call page
        ld hl,level3
        call print
        xor a                   ; back to bank 0, as 128 BASIC expects

page:   ld b,a                  ; page in RAM bank A at C000h
        ld a,(BANKM)
        and 0F8h                ; keep ROM and screen bits
        or b
        di
        ld (BANKM),a
        ld bc,PAGING
        out (c),a
        ei
        ret

print:  ld a,(hl)               ; print text up to END_TEXT
        cp END_TEXT
        ret z
        rst 10h
        inc hl
        jr print
main_end:

        bank 1
        org 0C000h
level1: db AT,6,2, INK,2, "Level 1 from bank 1 (C000h)", END_TEXT
level1_end:

        bank 3
        org 0C000h
level3: db AT,10,2, INK,1, "Level 3 from bank 3 (C000h)", END_TEXT
level3_end:

        end start
