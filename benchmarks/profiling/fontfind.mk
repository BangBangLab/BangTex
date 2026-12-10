# Include after a configured Web2C Makefile; GNU ld --wrap fits the static build.
fontfind_calls = findFontByName FcFontList FT_New_Face createFont kpathsea_make_tex
fontfind_flags = $(foreach f,$(fontfind_calls),-Xlinker --wrap=$(f))
.PHONY: fontfind
fontfind:
	$(CC) $(DEFS) $(DEFAULT_INCLUDES) $(INCLUDES) $(xetex_CPPFLAGS) $(CPPFLAGS) $(CFLAGS) -c $(PROBE_DIR)/fontfind_probe.c -o $(PROBE_OUT)/probe.o
	$(LIBTOOL) --tag=CXX --mode=link $(CXXLD) $(xetex_CXXFLAGS) $(CXXFLAGS) $(xetex_LDFLAGS) $(LDFLAGS) -o $(PROBE_OUT)/bangtex $(xetex_OBJECTS) $(PROBE_OUT)/probe.o $(fontfind_flags) $(xetex_LDADD) $(LIBS)
