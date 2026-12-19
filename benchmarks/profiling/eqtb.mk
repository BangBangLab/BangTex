# Use the daily build's generated definitions for memoryword and zeqtb.
eqtb_dir := $(dir $(abspath $(lastword $(MAKEFILE_LIST))))
include $(eqtb_dir)web2c-common.mk

.PHONY: eqtb-test
eqtb-test:
	test -n "$(OUT)"
	$(bt_libxetex_cc) $(bt_san_flags) -no-pie -o $(OUT) \
	  $(xe_dir)/bangtex-eqtb.c $(eqtb_dir)eqtb-test.c \
	  -Wl,--wrap=mmap -Wl,--wrap=write -Wl,--wrap=syscall \
	  ../kpathsea/.libs/libkpathsea.a
	ASAN_OPTIONS=detect_leaks=1 UBSAN_OPTIONS=halt_on_error=1 $(OUT)
