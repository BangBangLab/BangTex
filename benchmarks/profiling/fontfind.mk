# Include after a configured Web2C Makefile; GNU ld --wrap fits the static build.
include $(dir $(abspath $(lastword $(MAKEFILE_LIST))))web2c-common.mk

fontfind_calls = findFontByName FcFontList FT_New_Face createFont kpathsea_make_tex
fontfind_flags = $(foreach f,$(fontfind_calls),-Xlinker --wrap=$(f))
.PHONY: fontfind
fontfind:
	$(bt_cc) -c $(PROBE_DIR)/fontfind_probe.c -o $(PROBE_OUT)/probe.o
	$(bt_link) -o $(PROBE_OUT)/bangtex $(xetex_OBJECTS) $(PROBE_OUT)/probe.o $(fontfind_flags) $(xetex_LDADD) $(LIBS)
