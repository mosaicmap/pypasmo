; hello48.asm - pypasmo + DeZog: debugging in the source on the ZX Spectrum 48K
;
; Prints a text, flashes the border until a key is pressed and returns to Basic. Three
; comments below are DeZog commands (a log message, an assertion, a memory watch point);
; turn each kind on or off in the BREAKPOINTS pane.

CLS     equ 0D6Bh               ; ROM: clear the screen
CHANOPEN equ 1601h              ; ROM: open the channel in A (2 = upper screen)
BORDER  equ 0FEh                ; ULA port: bits 0-2 border colour, read = keyboard

AT      equ 16h                 ; print control codes
INK     equ 10h
END_TEXT equ 0FFh               ; end of the text (0 can be a parameter of AT / INK)

        org 8000h

start:  call CLS
        ld a,2
        call CHANOPEN
        ld hl,text
print:  ld a,(hl)
        ; LOGPOINT [PRINT] char ${A} from ${HL:hex16}
        cp END_TEXT
        jr z,flash
        rst 10h                 ; ROM: print the character in A
        inc hl
        jr print

flash:  ld c,0                  ; border colour
next:   ld a,c
        ; ASSERTION A < 8
        out (BORDER),a
        halt                    ; wait for the next frame (1/50 s)
        halt
        halt
        xor a                   ; read all keyboard rows
        in a,(BORDER)
        cpl
        and 1Fh                 ; a key is pressed when a bit is 0
        jr nz,done
        ld a,c
        inc a
        and 7
        ld c,a
        jr next

done:   ld a,7                  ; white border, back to Basic
        out (BORDER),a
        ret

text:   db AT,8,6, INK,2, "Hello from pypasmo!" ; WPMEM text, 3, r
        db AT,14,5, INK,0, "Press a key to stop"
        db END_TEXT

        end start
