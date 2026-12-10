# Supplemental diagnostic object only; keep the configured build read-only.
.PHONY: bidi-bound
bidi-bound:
	$(CC) $(DEFS) $(DEFAULT_INCLUDES) $(INCLUDES) $(libxetex_a_CPPFLAGS) $(CPPFLAGS) $(libxetex_a_CFLAGS) $(CFLAGS) -I$(BIDI_DIR) -I$(srcdir)/xetexdir -c $(BIDI_OUT)/XeTeX_ext.c -o $(BIDI_OUT)/libxetex_a-XeTeX_ext.o
	cp libxetex.a $(BIDI_OUT)/libxetex.a
	$(AR) r $(BIDI_OUT)/libxetex.a $(BIDI_OUT)/libxetex_a-XeTeX_ext.o
	$(LIBTOOL) --tag=CXX --mode=link $(CXXLD) $(xetex_CXXFLAGS) $(CXXFLAGS) $(xetex_LDFLAGS) $(LDFLAGS) -o $(BIDI_OUT)/bangtex $(xetex_OBJECTS) $(subst libxetex.a,$(BIDI_OUT)/libxetex.a,$(xetex_LDADD)) $(LIBS)
