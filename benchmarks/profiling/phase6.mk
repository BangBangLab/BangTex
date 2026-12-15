# Additional targets for the configured Web2C Makefile. Never touch its generated C.
phase6_dir := $(dir $(abspath $(lastword $(MAKEFILE_LIST))))
include $(phase6_dir)phase3.mk

trace_targets := phase6-probe phase6-sanitize phase7-probe phase7-sanitize phase8-probe phase8-sanitize
.PHONY: $(trace_targets)
phase6-probe phase6-sanitize: trace_source = phase6
phase6-probe phase6-sanitize: symbols = input_line bangtex_format_open bangtex_format_close
phase7-probe phase7-sanitize: trace_source = phase7
phase8-probe phase8-sanitize: trace_source = phase8
phase8-probe phase8-sanitize: symbols = input_line
phase7-probe phase7-sanitize phase8-probe phase8-sanitize: extra_trace = $(phase6_dir)phase7.ch
phase7-probe phase7-sanitize: symbols = input_line bangtex_format_open bangtex_format_close \
  findnativefont bangtex_reload_native_fonts kpse_find_file kpse_find_installed_tfm

phase6-probe phase7-probe phase8-probe: probe_linker = $(bt_link)
phase6-probe phase7-probe phase8-probe: probe_core_objs = $(phase1_objects)
phase6-probe phase7-probe phase8-probe: probe_prelink = $(bt_cc) -c $(phase6_dir)$(trace_source).c -o $(OUT)/probe.o
phase6-probe phase7-probe phase8-probe: probe_extra_objs = $(OUT)/probe.o

phase6-sanitize phase7-sanitize phase8-sanitize: probe_cflags = $(bt_san_flags)
phase6-sanitize phase7-sanitize phase8-sanitize: probe_linker = $(bt_san_link)
phase6-sanitize phase7-sanitize phase8-sanitize: probe_core_objs = $(bt_san_core_objs)
phase6-sanitize phase7-sanitize phase8-sanitize: probe_prelink = $(bt_compile_san_format_objs) && $(bt_cc) $(bt_san_flags) -c $(phase6_dir)$(trace_source).c -o $(OUT)/probe.o
phase6-sanitize phase7-sanitize phase8-sanitize: probe_extra_objs = $(OUT)/probe.o $(OUT)/stream.o $(OUT)/adapter.o $(OUT)/prefetch.o

$(trace_targets):
	$(call bt_build_web_variant,$(phase6_dir)phase6.ch $(extra_trace),\n@define procedure btphase();\n,$(probe_cflags) -include $(phase6_dir)phase6.h,$(probe_prelink),$(probe_extra_objs) $(foreach symbol,$(symbols),-Xlinker --wrap=$(symbol)),$(probe_linker),$(probe_core_objs))
