## Proxy Makefile.am to install zlib-ng compat headers for BangTex / TeX Live.
##
##   Copyright (C) 2009-2013 Peter Breitenlohner <tex-live@tug.org>
##   BangTex downstream adaptation for zlib-ng.
##
##   This file is free software; the copyright holder
##   gives unlimited permission to copy and/or distribute it,
##   with or without modifications, as long as this notice is preserved.
##
ZLIB_BLD = $(top_builddir)/zlib-ng-build

hdr_links = \
	$(ZLIB_BLD)/zlib.h \
	$(ZLIB_BLD)/zconf.h \
	$(ZLIB_BLD)/zlib_name_mangling.h

include $(top_srcdir)/../../am/hdr_links.am
