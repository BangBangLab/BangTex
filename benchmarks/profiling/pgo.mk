# Supplement to a configured Web2C Makefile. All new objects live in PGO_OUT.
.PHONY: pgo-check-link pgo-link pgo-ini pgo-core
pgo_cc = $(CC) $(DEFS) $(DEFAULT_INCLUDES) $(INCLUDES) $(xetex_CPPFLAGS) $(CPPFLAGS) $(xetex_CFLAGS) $(CFLAGS)
pgo_linker = $(LIBTOOL) --tag=CXX --mode=link $(CXXLD) $(xetex_CXXFLAGS) $(CXXFLAGS) $(xetex_LDFLAGS) $(LDFLAGS)
pgo_objects = $(subst xetex-xetex0.o,$(PGO_OUT)/xetex-xetex0.o,$(subst xetex-xetexini.o,$(PGO_OUT)/xetex-xetexini.o,$(xetex_OBJECTS)))
PGO_BIN ?= xetex

pgo-check-link:
	$(pgo_linker) -o $(PGO_OUT)/control $(xetex_OBJECTS) $(xetex_LDADD) $(LIBS)

pgo-link: pgo-ini pgo-core
	$(pgo_linker) $(PGO_LFLAGS) -o $(PGO_OUT)/$(PGO_BIN) $(pgo_objects) $(xetex_LDADD) $(LIBS)

pgo-ini:
	$(pgo_cc) $(PGO_CFLAGS) -c -o $(PGO_OUT)/xetex-xetexini.o xetexini.c

pgo-core:
	$(pgo_cc) $(PGO_CFLAGS) -c -o $(PGO_OUT)/xetex-xetex0.o xetex0.c
