# GNU/Linux diagnostics. OUT is an unused absolute directory.
phase4_dir := $(dir $(abspath $(lastword $(MAKEFILE_LIST))))
include $(phase4_dir)phase3.mk

phase4_wrap = input_line do_undump bangtex_format_read inflate bangtex_reload_native_fonts \
  hash_insert_normalized hash_insert_db read_line kpse_find_file kpse_find_installed_tfm \
  FcInit FcFontList findFontByName FT_New_Face
.PHONY: phase4-control phase4-lookup
phase4-control:
	test -n "$(OUT)" && mkdir "$(OUT)"
	$(bt_link) -o $(OUT)/bangtex $(xetex_OBJECTS) $(xetex_LDADD) $(LIBS)

# Keep the two private function addresses visible in diagnostic objects only.
phase4-lookup:
	test -n "$(OUT)" && mkdir "$(OUT)"
	$(bt_kpse_cc) -finstrument-functions -c $(srcdir)/../kpathsea/db.c -o $(OUT)/db.o
	$(bt_kpse_cc) -finstrument-functions -c $(srcdir)/../kpathsea/pathsearch.c -o $(OUT)/search.o
	objcopy --globalize-symbol=db_build $(OUT)/db.o
	objcopy --globalize-symbol=dir_cache_get $(OUT)/search.o
	$(bt_cc) -c $(phase4_dir)phase4-lookup.c -o $(OUT)/probe.o
	$(bt_link) -o $(OUT)/bangtex $(xetex_OBJECTS) $(OUT)/probe.o $(OUT)/db.o $(OUT)/search.o $(foreach f,$(phase4_wrap),-Xlinker --wrap=$(f)) $(xetex_LDADD) $(LIBS)

.PHONY: phase4-index
phase4-index:
	test -n "$(OUT)" && mkdir "$(OUT)"
	$(bt_kpse_cc) -c $(INDEX_SRC)/hash.c -o $(OUT)/hash.o
	$(bt_kpse_cc) -c $(INDEX_SRC)/db.c -o $(OUT)/db.o
	$(bt_link) -o $(OUT)/bangtex $(xetex_OBJECTS) $(OUT)/db.o $(OUT)/hash.o $(xetex_LDADD) $(LIBS)

.PHONY: phase4-sanitize
# Compile the code touched here, including the C++ font boundary and all
# BangTex-modified Kpathsea units, with sanitizers. Run phase2-sanitize first.
phase4-sanitize:
	test -f "$(OUT)/stream.o"
	$(bt_libxetex_cc) $(bt_san_flags) -c $(xe_dir)/XeTeX_ext.c -o $(OUT)/ext.o
	set -e; for f in $(bt_xetex_cpp_san_files); do \
	  $(bt_libxetex_cxx) $(bt_san_flags) -c $(xe_dir)/$$f.cpp -o $(OUT)/$$f.o; \
	done
	set -e; for f in $(bt_kpse_san_files); do \
	  case $$f in db|hash) src=$(INDEX_SRC)/$$f.c ;; *) src=$(srcdir)/../kpathsea/$$f.c ;; esac; \
	  $(bt_kpse_cc) $(bt_san_flags) -c $$src -o $(OUT)/kpse-$$f.o; \
	done
	$(bt_san_link) -o $(OUT)/checked $(bt_san_core_objs) $(OUT)/stream.o $(OUT)/adapter.o $(OUT)/prefetch.o $(OUT)/ext.o $(foreach f,$(bt_xetex_cpp_san_files),$(OUT)/$(f).o) $(foreach f,$(bt_kpse_san_files),$(OUT)/kpse-$(f).o) $(xetex_LDADD) $(LIBS)
