# Linux diagnostic only. Use a fresh, absolute OUT outside the Web2C build.
phase1_dir := $(dir $(abspath $(lastword $(MAKEFILE_LIST))))
include $(phase1_dir)web2c-common.mk

phase1_wrap = measure_native_node get_native_glyph get_native_italic_correction makeXDVGlyphArrayData find_pic_file kpathsea_make_tex bangtex_format_read
.PHONY: phase1
phase1:
	$(call bt_build_web_variant,$(phase1_dir)phase1.ch,\n@define function bttouch();\n@define procedure btpictureused;\n,-include $(phase1_dir)phase1.h,$(bt_cc) -c $(phase1_dir)phase1.c -o $(OUT)/probe.o,$(OUT)/probe.o $(foreach f,$(phase1_wrap),-Xlinker --wrap=$(f)))
