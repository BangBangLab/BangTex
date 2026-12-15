# Supplement a configured Web2C makefile. OUT must be a new absolute directory.
phase2_dir := $(dir $(abspath $(lastword $(MAKEFILE_LIST))))
include $(phase2_dir)phase1.mk

.PHONY: token-fast token-probe
token-fast: changes = $(phase2_dir)token-fast.ch
token-probe: changes = $(phase2_dir)token-probe.ch
token-probe: defines = \n@define procedure btcount();\n@define type btstamp;\n@define function btbegin;\n@define procedure btfinish();\n
token-probe: hooks = -include $(phase2_dir)token-probe.h
token-probe: probe_cmd = $(bt_cc) -c $(phase2_dir)token-probe.c -o $(OUT)/probe.o
token-probe: extra = $(OUT)/probe.o -Xlinker --wrap=bangtex_format_read
token-fast token-probe:
	$(call bt_build_web_variant,$(changes),$(defines),$(hooks),$(probe_cmd),$(extra))

# Instrument the interpreter, Web2C bridge and private format transport.
# Reuse configured third-party libraries, which do not have sanitizer coverage.
.PHONY: phase2-sanitize
phase2-sanitize:
	test -n "$(OUT)" && mkdir "$(OUT)"
	$(bt_compile_san_format_objs)
	$(bt_cc) $(bt_san_flags) -c xetex0.c -o $(OUT)/core.o
	$(bt_cc) $(bt_san_flags) -c xetexini.c -o $(OUT)/ini.o
	$(bt_san_link) -o $(OUT)/bangtex $(bt_san_core_objs) $(OUT)/stream.o $(OUT)/adapter.o $(OUT)/prefetch.o $(xetex_LDADD) $(LIBS)
