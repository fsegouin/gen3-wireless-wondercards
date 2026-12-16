@ The sender's screen graphics (graphics/kiosk/), which kiosk_screen.c draws
@ with. Its fonts are in include/kiosk_glyphs.h (tools/kiosk_font.py).
	.section .rodata
	.align 2, 0
	.global gKioskFrameGfx
gKioskFrameGfx:
	.incbin "graphics/kiosk/frame.4bpp"
	.global gKioskIconsGfx
gKioskIconsGfx:
	.incbin "graphics/kiosk/icons.4bpp"
	.global gKioskSpritesGfx
gKioskSpritesGfx:
	.incbin "graphics/kiosk/sprites.4bpp"
	.global gKioskAdapterGfx
gKioskAdapterGfx:
	.incbin "graphics/kiosk/adapter.4bpp"
	.global gKioskLampGfx
gKioskLampGfx:
	.incbin "graphics/kiosk/lamp.4bpp"
