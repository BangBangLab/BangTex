# Shared Web2C/XeTeX compilation, linking, and sanitizer rules for profiling Makefiles.
ifndef BT_WEB2C_COMMON_MK
BT_WEB2C_COMMON_MK := 1

bt_prof_dir := $(dir $(abspath $(lastword $(MAKEFILE_LIST))))
xe_dir = $(srcdir)/xetexdir
INDEX_SRC ?= $(srcdir)/../kpathsea

bt_cc = $(CC) $(DEFS) $(DEFAULT_INCLUDES) $(INCLUDES) $(xetex_CPPFLAGS) $(CPPFLAGS) $(xetex_CFLAGS) $(CFLAGS)
bt_libxetex_cc = $(CC) $(DEFS) $(DEFAULT_INCLUDES) $(INCLUDES) $(libxetex_a_CPPFLAGS) $(CPPFLAGS) $(libxetex_a_CFLAGS) $(CFLAGS)
bt_libxetex_cxx = $(CXX) $(DEFS) $(DEFAULT_INCLUDES) $(INCLUDES) $(libxetex_a_CPPFLAGS) $(CPPFLAGS) $(libxetex_a_CXXFLAGS) $(CXXFLAGS)
bt_kpse_cc = $(CC) -I$(INDEX_SRC)/include $(DEFS) -I../kpathsea -I$(srcdir)/../kpathsea $(KPATHSEA_INCLUDES) -DMAKE_KPSE_DLL $(CFLAGS)
bt_link = $(LIBTOOL) --tag=CXX --mode=link $(CXXLD) $(xetex_CXXFLAGS) $(CXXFLAGS) $(xetex_LDFLAGS) $(LDFLAGS)

bt_san_flags = -fsanitize=address,undefined -fno-omit-frame-pointer -O1 -g
bt_san_link = $(LIBTOOL) --tag=CXX --mode=link $(CXX) -Xcompiler -no-pie -Xcompiler -fsanitize=address,undefined

bt_replace_interp_objs = $(subst xetex-xetex0.o,$(1),$(subst xetex-xetexini.o,$(2),$(xetex_OBJECTS)))
bt_san_core_objs = $(subst xetexdir/xetex-xetexextra.o,$(OUT)/extra.o,$(call bt_replace_interp_objs,$(OUT)/core.o,$(OUT)/ini.o)) $(OUT)/eqtb.o

# Complete list of BangTex-modified Kpathsea and libxetex C++ sources for sanitizers.
bt_kpse_san_files = cnf db dir expand hash kpathsea pathsearch str-list tex-file tex-make
bt_xetex_cpp_san_files = XeTeXFontInst XeTeXFontMgr XeTeXFontMgr_FC XeTeXLayoutInterface

# Compatibility aliases used by existing phase Makefiles.
phase1_cc = $(bt_cc)
phase1_objects = $(call bt_replace_interp_objs,$(OUT)/core.o,$(OUT)/ini.o)
phase3_link = $(bt_link)
san_flags = $(bt_san_flags)
san_objects = $(bt_san_core_objs)

# Compile BangTex format transport + Web2C bridge with sanitizers into $(OUT).
bt_compile_san_format_objs = \
	$(bt_libxetex_cc) $(bt_san_flags) -c $(xe_dir)/bangtex-eqtb.c -o $(OUT)/eqtb.o && \
	$(bt_libxetex_cc) $(bt_san_flags) -c $(xe_dir)/bangtex-format.c -o $(OUT)/stream.o && \
	$(bt_libxetex_cc) $(bt_san_flags) -c $(xe_dir)/bangtex-format-web.c -o $(OUT)/adapter.o && \
	$(bt_libxetex_cc) $(bt_san_flags) -c $(xe_dir)/format-prefetch.c -o $(OUT)/prefetch.o && \
	$(bt_cc) $(bt_san_flags) -c $(xe_dir)/xetexextra.c -o $(OUT)/extra.o

# Build an isolated WEB variant in a fresh absolute $(OUT) directory.
# $(1): extra .ch files
# $(2): printf string appended to xetex.defines (may be empty)
# $(3): extra flags for core.o / ini.o (e.g. -include ... or $(bt_san_flags))
# $(4): extra compile commands before link (e.g. probe.o or san objects)
# $(5): extra link inputs / flags (objects and -Xlinker --wrap=...)
# $(6): linker command (defaults to $(bt_link))
# $(7): object list replacing $(xetex_OBJECTS) (defaults to $(phase1_objects))
define bt_build_web_variant
	test -n "$(OUT)" && mkdir "$(OUT)"
	./tie -c $(OUT)/xetex.ch $(srcdir)/xetexdir/xetex.web $(CURDIR)/xetex.ch $(1)
	cd $(OUT) && WEBINPUTS=.:$(srcdir)/xetexdir $(SHELL) $(CURDIR)/tangle-sh xetex-tangle $(CURDIR)/otangle xetex xetex
	cmp xetex.pool $(OUT)/xetex.pool
	ln -s $(CURDIR)/web2c $(OUT)/web2c
	mkdir -p $(OUT)/src/xetexdir
	ln -s $(srcdir)/web2c $(OUT)/src/web2c
	ln -s $(srcdir)/synctexdir $(OUT)/src/synctexdir
	cat $(srcdir)/xetexdir/xetex.defines > $(OUT)/src/xetexdir/xetex.defines
	if test -n '$(2)'; then printf '$(2)' >> $(OUT)/src/xetexdir/xetex.defines; fi
	cd $(OUT) && srcdir=$(OUT)/src $(SHELL) $(srcdir)/web2c/convert xetex
	$(bt_cc) $(3) -c $(OUT)/xetex0.c -o $(OUT)/core.o
	$(bt_cc) $(3) -c $(OUT)/xetexini.c -o $(OUT)/ini.o
	$(4)
	$(if $(6),$(6),$(bt_link)) -o $(OUT)/bangtex $(if $(7),$(7),$(phase1_objects)) $(5) $(xetex_LDADD) $(LIBS)
endef

endif
