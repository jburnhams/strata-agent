#!/bin/bash
set -eu
source "$(dirname "$0")/../_cpp.sh"
fetch https://github.com/madler/zlib/releases/download/v1.3.2/zlib-1.3.2.tar.gz bb329a0a2cd0274d05519d61c667c062e06990d72e125ee2dfa8de64f0119d16
cm "$dir" -DZLIB_BUILD_SHARED=OFF -DZLIB_BUILD_TESTING=OFF
export CFLAGS="$CFLAGS $emulated -O3 -I$prefix/include" LDFLAGS="$LDFLAGS -L$prefix/lib $libs" ZLIB_ROOT="$prefix"
export PKG_CONFIG=/bin/false
sed -i '/Extension("PIL._imagingtk"/d' setup.py
off=()
for f in jpeg tiff freetype raqm lcms webp jpeg2000 imagequant xcb avif; do off+=("-C$f=disable"); done
python -m pip wheel --no-deps --no-build-isolation -v -w "$WHEEL_DIR" . -Cplatform-guessing=disable "${off[@]}"
