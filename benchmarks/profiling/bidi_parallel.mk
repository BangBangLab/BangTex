# Supplemental diagnostic object only; keep the configured build read-only.
include $(dir $(abspath $(lastword $(MAKEFILE_LIST))))web2c-common.mk

.PHONY: bidi-bound
bidi-bound:
	$(bt_libxetex_cc) -I$(BIDI_DIR) -I$(xe_dir) -c $(BIDI_OUT)/XeTeX_ext.c -o $(BIDI_OUT)/libxetex_a-XeTeX_ext.o
	cp libxetex.a $(BIDI_OUT)/libxetex.a
	$(AR) r $(BIDI_OUT)/libxetex.a $(BIDI_OUT)/libxetex_a-XeTeX_ext.o
	$(bt_link) -o $(BIDI_OUT)/bangtex $(xetex_OBJECTS) $(subst libxetex.a,$(BIDI_OUT)/libxetex.a,$(xetex_LDADD)) $(LIBS)
