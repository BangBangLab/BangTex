# Supplement to a configured Web2C Makefile. All new objects live in PGO_OUT.
include $(dir $(abspath $(lastword $(MAKEFILE_LIST))))web2c-common.mk

.PHONY: pgo-check-link pgo-link pgo-ini pgo-core
pgo_objects = $(call bt_replace_interp_objs,$(PGO_OUT)/xetex-xetex0.o,$(PGO_OUT)/xetex-xetexini.o)
PGO_BIN ?= xetex

pgo-check-link:
	$(bt_link) -o $(PGO_OUT)/control $(xetex_OBJECTS) $(xetex_LDADD) $(LIBS)

pgo-link: pgo-ini pgo-core
	$(bt_link) $(PGO_LFLAGS) -o $(PGO_OUT)/$(PGO_BIN) $(pgo_objects) $(xetex_LDADD) $(LIBS)

pgo-ini:
	$(bt_cc) $(PGO_CFLAGS) -c -o $(PGO_OUT)/xetex-xetexini.o xetexini.c

pgo-core:
	$(bt_cc) $(PGO_CFLAGS) -c -o $(PGO_OUT)/xetex-xetex0.o xetex0.c
