dnl Process this file with autoconf to produce a configure script.
dnl
dnl   Copyright (C) 2009-2013 Peter Breitenlohner <tex-live@tug.org>
dnl   BangTex downstream adaptation to build zlib-ng in zlib-compat mode.
dnl
dnl   This file is free software; the copyright holder
dnl   gives unlimited permission to copy and/or distribute it,
dnl   with or without modifications, as long as this notice is preserved.
dnl
m4_include([version.ac])[] dnl define zlib_version
AC_INIT([zlib-ng (BangTex)], zlib_version, [tex-k@tug.org])
AC_PREREQ([2.65])
AC_CONFIG_SRCDIR([zlib-ng-]zlib_version[/zlib.h.in])
AC_CONFIG_AUX_DIR([../../build-aux])
AC_CONFIG_MACRO_DIR([../../m4])

KPSE_BASIC([zlib])

AC_PROG_CC
AC_CHECK_TOOL([AR], [ar], [ar])
AC_PROG_RANLIB
AC_PROG_LN_S

AM_CONDITIONAL([build], [test "x$enable_build" != xno])

AC_SUBST([ZLIB_TREE], [zlib-ng-]zlib_version)

dnl Configure zlib-ng in static zlib-compat mode inside zlib-ng-build/.
dnl Strip C89-only warning flags (e.g. -Wdeclaration-after-statement) that
dnl BangTex enables for Web2C C sources but do not apply to C11 zlib-ng.
zng_cflags=
for flag in ${CFLAGS:-"-O3"}; do
  case "$flag" in
    -Wdeclaration-after-statement) ;;
    *) zng_cflags="$zng_cflags $flag" ;;
  esac
done
zng_cflags="${zng_cflags# }"

zng_src=`cd "$srcdir/$ZLIB_TREE" && pwd`
zng_cross=
if test "x$cross_compiling" = xyes && test -n "$host_alias"; then
  zng_cross="${host_alias}-"
fi

AS_MKDIR_P([zlib-ng-build])
AC_MSG_NOTICE([configuring $ZLIB_TREE in zlib-ng-build (--zlib-compat --static)])
(
  cd zlib-ng-build || exit 1
  CC="$CC" AR="$AR" RANLIB="$RANLIB" CFLAGS="$zng_cflags" LDFLAGS="$LDFLAGS" \
    CROSS_PREFIX="$zng_cross" "$zng_src/configure" --zlib-compat --static
) || AC_MSG_ERROR([failed to configure $ZLIB_TREE])

AC_CONFIG_FILES([Makefile include/Makefile])

AC_OUTPUT
