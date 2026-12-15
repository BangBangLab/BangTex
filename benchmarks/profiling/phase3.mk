# Linux diagnostics, used in addition to a configured Web2C Makefile.
phase3_dir := $(dir $(abspath $(lastword $(MAKEFILE_LIST))))
include $(phase3_dir)phase2.mk

.PHONY: format-trace sanitize-lookup
format-trace:
	test -n "$(OUT)" && mkdir "$(OUT)"
	$(bt_cc) -c $(phase3_dir)format-trace.c -o $(OUT)/trace.o
	$(bt_link) -o $(OUT)/bangtex $(xetex_OBJECTS) $(OUT)/trace.o -Xlinker --wrap=bangtex_format_read $(xetex_LDADD) $(LIBS)
	$(CC) -O2 -I$(xe_dir) $(ZLIB_INCLUDES) -o $(OUT)/chunks $(phase3_dir)format-chunks.c $(ZLIB_LIBS)

# Run phase2-sanitize first. Instrument all BangTex-modified Kpathsea files
# using the same generated headers and Makefile flags as the interpreter.
sanitize-lookup:
	test -f "$(OUT)/stream.o"
	set -e; for f in $(bt_kpse_san_files); do \
	  $(bt_kpse_cc) $(bt_san_flags) -c $(srcdir)/../kpathsea/$$f.c -o $(OUT)/kpse-$$f.o; \
	done
	$(bt_san_link) -o $(OUT)/lookup $(bt_san_core_objs) $(OUT)/stream.o $(OUT)/adapter.o $(OUT)/prefetch.o $(foreach f,$(bt_kpse_san_files),$(OUT)/kpse-$(f).o) $(xetex_LDADD) $(LIBS)

# Build integrated prefetch vs synchronous format transport variants.
.PHONY: prefetch prefetch-stats phase3-sync
prefetch-stats: stats = -DBT_PREFETCH_STATS
prefetch prefetch-stats:
	test -n "$(OUT)" && mkdir "$(OUT)"
	$(bt_libxetex_cc) -DBANGTEX_HAVE_PREFETCH=1 $(stats) -c $(xe_dir)/format-prefetch.c -o $(OUT)/prefetch.o
	$(bt_libxetex_cc) -DBANGTEX_HAVE_PREFETCH=1 -c $(xe_dir)/bangtex-format.c -o $(OUT)/stream.o
	$(bt_link) -o $(OUT)/bangtex $(xetex_OBJECTS) $(OUT)/stream.o $(OUT)/prefetch.o $(xetex_LDADD) $(LIBS)

phase3-sync:
	test -n "$(OUT)" && mkdir "$(OUT)"
	$(bt_cc) -UBANGTEX_HAVE_PREFETCH -c $(xe_dir)/bangtex-format.c -o $(OUT)/stream.o
	$(bt_link) -o $(OUT)/bangtex $(xetex_OBJECTS) $(OUT)/stream.o $(xetex_LDADD) $(LIBS)

# Instrument the integrated transport and bridge, including the producer.
.PHONY: reader-tsan reader-stats
reader-tsan: reader_flags = -g -O1 -fno-omit-frame-pointer -fsanitize=thread
reader-tsan: reader_link = -Xcompiler -no-pie -Xcompiler -fsanitize=thread
reader-stats: reader_flags = -DBT_PREFETCH_STATS
reader-tsan reader-stats:
	test -n "$(OUT)" && mkdir "$(OUT)"
	$(bt_libxetex_cc) $(reader_flags) -c $(xe_dir)/format-prefetch.c -o $(OUT)/prefetch.o
	$(bt_libxetex_cc) $(reader_flags) -c $(xe_dir)/bangtex-format.c -o $(OUT)/stream.o
	$(bt_libxetex_cc) $(reader_flags) -c $(xe_dir)/bangtex-format-web.c -o $(OUT)/adapter.o
	$(LIBTOOL) --tag=CXX --mode=link $(CXX) $(reader_link) -o $(OUT)/bangtex $(xetex_OBJECTS) $(OUT)/prefetch.o $(OUT)/stream.o $(OUT)/adapter.o $(xetex_LDADD) $(LIBS)
