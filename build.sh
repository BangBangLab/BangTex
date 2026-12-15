#!/usr/bin/env bash
#
# Copyright (c) 2005-2011 Martin Schröder <martin@luatex.org>
# Copyright (c) 2009-2011 Taco Hoekwater <taco@luatex.org>
# Copyright (c) 2011-2013 Khaled Hosny <khaledhosny@eglug.org>
#
# Permission to use, copy, modify, and distribute this software for any
# purpose with or without fee is hereby granted, provided that the above
# copyright notice and this permission notice appear in all copies.
#
# THE SOFTWARE IS PROVIDED "AS IS" AND THE AUTHOR DISCLAIMS ALL WARRANTIES
# WITH REGARD TO THIS SOFTWARE INCLUDING ALL IMPLIED WARRANTIES OF
# MERCHANTABILITY AND FITNESS. IN NO EVENT SHALL THE AUTHOR BE LIABLE FOR
# ANY SPECIAL, DIRECT, INDIRECT, OR CONSEQUENTIAL DAMAGES OR ANY DAMAGES
# WHATSOEVER RESULTING FROM LOSS OF USE, DATA OR PROFITS, WHETHER IN AN
# ACTION OF CONTRACT, NEGLIGENCE OR OTHER TORTIOUS ACTION, ARISING OUT OF
# OR IN CONNECTION WITH THE USE OR PERFORMANCE OF THIS SOFTWARE.
#
# Build the BangTex fork using the upstream XeTeX build target.
# ----------
# Options:
#      --full      : build all Web2C programs separately in build/full-obj
#      --make      : only make, no make distclean; configure
#      --parallel  : make -j 2 -l 3.0
#      --nostrip   : do not strip binary
#      --syslibs   : build with system libraries instead of TL tree ones
#      --warnings= : enable compiler warnings
#      --mingw     : crosscompile for mingw32 from i-386linux
#      --host=     : target system for mingw32 cross-compilation
#      --build=    : build system for mingw32 cross-compilation
#      --arch=     : crosscompile for ARCH on OS X
#      --debug     : CFLAGS="-g -O0" --warnings=max --nostrip
#      --profile   : CFLAGS="-pg" --nostrip
$DEBUG

# try to find bash, in case the standard shell is not capable of
# handling the generated configure's += variable assignments
if which bash >/dev/null
then
 CONFIG_SHELL=`which bash`
 export CONFIG_SHELL
fi

# try to find gnu make; we may need it
MAKE=make;
if make -v 2>&1| grep "GNU Make" >/dev/null
then 
  echo "Your make is a GNU-make; I will use that"
elif gmake -v >/dev/null 2>&1
then
  MAKE=gmake;
  export MAKE;
  echo "You have a GNU-make installed as gmake; I will use that"
else
  echo "I can't find a GNU-make; I'll try to use make and hope that works." 
  echo "If it doesn't, please install GNU-make."
fi

ONLY_MAKE=FALSE
FULL=FALSE
STRIP_XETEX=TRUE
SYSTEM_LIBS=FALSE
WARNINGS=yes
MINGWCROSS=FALSE
CONFHOST=
CONFBUILD=
MACCROSS=FALSE
JOBS_IF_PARALLEL=${JOBS_IF_PARALLEL:-3}
MAX_LOAD_IF_PARALLEL=${MAX_LOAD_IF_PARALLEL:-2}

CFLAGS="${CFLAGS:--O2 -g -fcommon} -Wdeclaration-after-statement -Wno-parentheses-equality"
export CXXFLAGS="${CXXFLAGS:--O2 -g -std=gnu++11}"

until [ -z "$1" ]; do
  case "$1" in
    --full      ) FULL=TRUE          ;;
    --make      ) ONLY_MAKE=TRUE     ;;
    --nostrip   ) STRIP_XETEX=FALSE  ;;
    --debug     ) STRIP_XETEX=FALSE; WARNINGS=max; CFLAGS="$CFLAGS -g -O0"; CXXFLAGS="$CXXFLAGS -g -O0"; OBJCXXFLAGS="$OBJCXXFLAGS -g -O0";;
    --profile   ) STRIP_XETEX=FALSE; CFLAGS="-pg $CFLAGS"; CXXFLAGS="-pg $CXXFLAGS"; OBJCXXFLAGS="-pg $OBJCXXFLAGS";;
    --syslibs   ) SYSTEM_LIBS=TRUE   ;;
    --warnings=*) WARNINGS=`echo $1 | sed 's/--warnings=\(.*\)/\1/' `        ;;
    --mingw     ) MINGWCROSS=TRUE    ;;
    --host=*    ) CONFHOST="$1"      ;;
    --build=*   ) CONFBUILD="$1"     ;;
    --parallel  ) MAKE="$MAKE -j $JOBS_IF_PARALLEL -l $MAX_LOAD_IF_PARALLEL" ;;
    --arch=*    ) MACCROSS=TRUE; ARCH=`echo $1 | sed 's/--arch=\(.*\)/\1/' ` ;;
    *           ) echo "ERROR: invalid build.sh parameter: $1"; exit 1       ;;
  esac
  shift
done

#
STRIP=strip
XETEXEXE=xetex
BANGTEXEXE=bangtex

WARNINGFLAGS=--enable-compiler-warnings=$WARNINGS

OUT=build

if [ "$MINGWCROSS" = "TRUE" ]
then
  OUT=build-windows
  XETEXEXE=xetex.exe
  BANGTEXEXE=bangtex.exe
  OLDPATH=$PATH
  PATH=/usr/mingw32/bin:$PATH
  CFLAGS="-mtune=nocona -g -O3 $CFLAGS"
  CXXFLAGS="-mtune=nocona -g -O3 $CXXFLAGS"
  : ${CONFHOST:=--host=i586-mingw32msvc}
  : ${CONFBUILD:=--build=i686-linux-gnu}
  STRIP="${CONFHOST#--host=}-strip"
  LDFLAGS="-Wl,--large-address-aware $CFLAGS"
  export CFLAGS CXXFLAGS LDFLAGS
fi

if [ "$MACCROSS" = "TRUE" ]
then
  # make sure that architecture parameter is valid
  case $ARCH in
    i386 | x86_64 | ppc | ppc64 ) ;;
    * ) echo "ERROR: architecture $ARCH is not supported"; exit 1;;
  esac
  OUT=build-$ARCH
  CFLAGS="-arch $ARCH -g -O2 $CFLAGS"
  CXXFLAGS="-arch $ARCH -g -O2 $CXXFLAGS"
  OBJCXXFLAGS="-arch $ARCH -g -O2 $OBJCXXFLAGS"
  LDFLAGS="-arch $ARCH $LDFLAGS" 
  export CFLAGS CXXFLAGS OBJCXXFLAGS LDFLAGS
fi

export CFLAGS
B="$OUT/bangtex-obj"
if [ "$FULL" = TRUE ]; then
  B="$OUT/full-obj"
fi
SOURCE_CONFIGURE="$PWD/source/configure"

# xdvipdfmx has been merged into dvipdfmx and is now maintained
# in the TeX Live sources

# ----------
# clean up, if needed
if [ -r "$B"/Makefile -a $ONLY_MAKE = "FALSE" ]
then
  rm -rf "$B"
elif [ ! -r "$B"/Makefile ]
then
    ONLY_MAKE=FALSE
fi

if [ ! -r ./source/configure ] || [ ! -r ./source/libs/luajit/configure ]
then
    ./source/autogen.sh || exit 1
    ONLY_MAKE=FALSE
fi

if [ ! -r "$B" ]
then
  mkdir -p "$B" || exit 1
fi

(
    cd "$B" || exit 1

    CONF_OPTIONS="\
        --disable-all-pkgs \
        --disable-shared    \
        --enable-largefile \
        --enable-silent-rules \
        --enable-xetex  \
        --without-system-ptexenc \
        --without-system-kpathsea \
        --without-mf-x-toolkit --without-x "

    if [ "$FULL" = TRUE ]; then
      CONF_OPTIONS="$CONF_OPTIONS --enable-web2c --enable-etex --enable-web-progs \
        --enable-synctex --enable-ptex --enable-eptex --enable-uptex --enable-euptex \
        --enable-aleph --enable-pdftex --enable-luatex --enable-luajittex \
        --enable-mp --enable-pmp --enable-upmp --enable-mf --enable-mf-nowin \
        --enable-mflua --enable-mfluajit --enable-tex"
    else
      CONF_OPTIONS="$CONF_OPTIONS --disable-ptex"
    fi

    if [ "$SYSTEM_LIBS" = "TRUE" ]
    then
      CONF_OPTIONS="$CONF_OPTIONS \
        --with-system-poppler \
        --with-system-freetype2 \
        --with-system-libpng \
        --with-system-teckit \
        --with-system-zlib \
        --with-system-icu \
        --with-system-graphite2 \
        --with-system-harfbuzz "
    else
      CONF_OPTIONS="$CONF_OPTIONS \
        --without-system-poppler \
        --without-system-freetype2 \
        --without-system-libpng \
        --without-system-teckit \
        --without-system-zlib \
        --without-system-icu \
        --without-system-graphite2 \
        --without-system-harfbuzz "
    fi

    if [ "$ONLY_MAKE" = "FALSE" ]
    then
        TL_MAKE=$MAKE "$SOURCE_CONFIGURE" '--program-transform-name=s/^xetex$/bangtex/' $CONFHOST $CONFBUILD $WARNINGFLAGS $CONF_OPTIONS || exit 1
    fi

    $MAKE || exit 1
    if [ "$FULL" = FALSE ]; then
      # The minimal configuration builds these on demand. Refresh each
      # nested Makefile once before parallel stamp targets can race.
      $MAKE -C texk/kpathsea libkpathsea.la || exit 1
      $MAKE -C texk/web2c/web2c || exit 1
    fi
    $MAKE -C texk/web2c $XETEXEXE || exit 1
) || exit $?

if [ "$FULL" = TRUE ]; then
  echo "Web2C programs built in $B/texk/web2c"
  exit 0
fi

if [ "$STRIP_XETEX" = "TRUE" ]
then
  $STRIP "$B"/texk/web2c/$XETEXEXE || exit 1
else
  echo "BangTex binary not stripped"
fi

if [ "$MINGWCROSS" = "TRUE" ]
then
  PATH=$OLDPATH
fi

# Web2C keeps its internal xetex target; expose only bangtex at the top level.
cp "$B/texk/web2c/$XETEXEXE" "$OUT/$BANGTEXEXE" || exit 1
if [ "$MINGWCROSS" = FALSE ] && [ "$MACCROSS" = FALSE ] &&
   [ -r tools/bangtex-preamble-check.c ] &&
   pkg-config --exists fontconfig 2>/dev/null; then
  CHECK_CC="${CC:-cc}"
  FC_CFLAGS=$(pkg-config --cflags fontconfig)
  FC_LIBS=$(pkg-config --libs fontconfig)
  $CHECK_CC -O2 -Wall -Wextra -Werror -pthread $FC_CFLAGS \
    tools/bangtex-preamble-check.c -o "$OUT/bangtex-preamble-check" $FC_LIBS || exit 1
  if [ "$STRIP_XETEX" = "TRUE" ]; then
    $STRIP "$OUT/bangtex-preamble-check" || exit 1
  fi
fi
if [ "$MINGWCROSS" = FALSE ] && [ "$MACCROSS" = FALSE ] &&
   [ ! -e "$OUT/xdvipdfmx" ] && [ ! -L "$OUT/xdvipdfmx" ]; then
  driver=$(type -P xdvipdfmx)
  if [ -n "$driver" ]; then
    ln -s "$driver" "$OUT/xdvipdfmx" || exit 1
  fi
fi
ls -l "$OUT/$BANGTEXEXE"
