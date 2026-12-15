## Proxy Makefile.am to build zlib-ng (zlib-compat mode) for BangTex / TeX Live.
##
##   Copyright (C) 2009-2015 Peter Breitenlohner <tex-live@tug.org>
##   BangTex downstream adaptation for zlib-ng.
##
##   This file is free software; the copyright holder
##   gives unlimited permission to copy and/or distribute it,
##   with or without modifications, as long as this notice is preserved.
##
EXTRA_DIST = $(ZLIB_TREE)

# Files not to be distributed
include $(srcdir)/../../am/dist_hook.am
NEVER_NAMES += $(NEVER_NAMES_SUB)

SUBDIRS = . include

all-local: libz.a

libz.a: zlib-ng-build/Makefile
	$(MAKE) -C zlib-ng-build libz.a
	cp -f zlib-ng-build/libz.a libz.a

## Tests
##
if build
check_DATA = zlib-ng-build/minigzip zlib-ng-build/example
dist_check_SCRIPTS = zlib.test
TESTS = zlib.test
endif build

zlib-ng-build/minigzip zlib-ng-build/example: libz.a
	$(MAKE) -C zlib-ng-build minigzip example

CLEANFILES = libz.a foo.gz foo_gz

clean-local:
	if test -f zlib-ng-build/Makefile; then $(MAKE) -C zlib-ng-build clean; fi

distclean-local:
	rm -rf zlib-ng-build

# Rebuild
rebuild_prereq =
rebuild_target = all

include $(srcdir)/../../am/rebuild.am
