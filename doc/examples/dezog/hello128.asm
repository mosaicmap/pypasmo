; hello128.asm - pypasmo + DeZog: debugging in the source on the ZX Spectrum 128K
;
; Two routines at the same address C000h, one in bank 1 and one in bank 3. DeZog knows
; which bank is paged in, so stepping (F11) goes to the right one of them.

CLS     equ 0D6Bh               ; ROM: clear the screen
CHANOPEN equ 1601h              ; ROM: open the channel in A (2 = upper screen)
BANKM   equ 5B5Ch               ; system variable: last value written to port 7FFDh
PAGING  equ 7FFDh               ; bits 0-2: RAM bank at C000h

AT      equ 16h
INK     equ 10h
END_TEXT equ 0FFh

        org 8000h               ; bank 2 (always at 8000h)

start:  call CLS
        ld a,2
        call CHANOPEN
        ld a,BANK_OF hello1     ; page in bank 1
        call page
        call hello1
        ld a,BANK_OF hello3     ; page in bank 3: the same address, another routine
        call page
        call hello3
        xor a                   ; back to bank 0, as Basic expects
        call page
        ld hl,text0
        jr print                ; print and return to Basic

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

text0:  db AT,14,2, INK,0, "Back in bank 0, done.", END_TEXT

        bank 1
        org 0C000h
hello1: ld hl,text1             ; runs at C000h in bank 1
        jp print
text1:  db AT,6,2, INK,2, "Hello from bank 1 (C000h)", END_TEXT

        bank 3
        org 0C000h
hello3: ld hl,text3             ; runs at C000h in bank 3
        jp print
text3:  db AT,10,2, INK,1, "Hello from bank 3 (C000h)", END_TEXT

        end start
