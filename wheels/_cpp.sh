# Shared by the model kit's recipes (manifold3d, python-fcl, pillow): sourced from their build.sh.
# C++ throws abort (numpy's noexcept.c): wasm exception handling is not used.
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
emulated="-D_WASI_EMULATED_MMAN -D_WASI_EMULATED_PROCESS_CLOCKS -D_WASI_EMULATED_GETPID -D_WASI_EMULATED_SIGNAL"
libs="-lwasi-emulated-mman -lwasi-emulated-process-clocks -lwasi-emulated-getpid -lwasi-emulated-signal"
work=$PWD
deps=$work/deps; prefix=$work/prefix; mkdir -p "$deps" "$prefix"
sdk=$(dirname "$(dirname "${CC%% *}")")
$CC $CFLAGS -c "$here/numpy/noexcept.c" -o "$deps/noexcept.o"
rm -f "$deps/libnoexcept.a"; "$sdk/bin/llvm-ar" rcs "$deps/libnoexcept.a" "$deps/noexcept.o"

fetch() { # url sha256 -> unpacked directory name in $dir
  local f="$deps/$(echo "$1" | sha256sum | cut -c1-12).tar.gz"
  curl -sSfL "$1" -o "$f"
  echo "$2  $f" | sha256sum -c --quiet
  dir=$deps/$(tar tzf "$f" | head -1 | cut -d/ -f1)
  tar xzf "$f" -C "$deps"
}

cat > "$deps/project.cmake" <<CMAKE
# CMake's WASI platform has no shared libraries; extensions are shared libraries for eryx's linker.
set_property(GLOBAL PROPERTY TARGET_SUPPORTS_SHARED_LIBS TRUE)
set(CMAKE_SHARED_MODULE_CREATE_C_FLAGS "-shared")
set(CMAKE_SHARED_MODULE_CREATE_CXX_FLAGS "-shared")
CMAKE
cmake_args=(
  -DCMAKE_TOOLCHAIN_FILE="$sdk/share/cmake/wasi-sdk-p2.cmake" -DWASI_SDK_PREFIX="$sdk"
  -DCMAKE_LIBRARY_ARCHITECTURE=wasm32-wasip2 -DCMAKE_BUILD_TYPE=Release -DCMAKE_POSITION_INDEPENDENT_CODE=ON -DBUILD_SHARED_LIBS=OFF
  -DCMAKE_C_FLAGS="-fPIC $emulated" -DCMAKE_CXX_FLAGS="-fPIC $emulated"
  -DCMAKE_INSTALL_PREFIX="$prefix" -DCMAKE_PREFIX_PATH="$prefix" -DCMAKE_SYSROOT="$sdk/share/wasi-sysroot" -DCMAKE_FIND_ROOT_PATH="$prefix;$sdk/share/wasi-sysroot"
  -DCMAKE_POLICY_VERSION_MINIMUM=3.5
)
cm() { # source extra-args...: configure, build and install a static dependency
  local src=$1; shift
  cmake -S "$src" -B "$src/_build" -G Ninja "${cmake_args[@]}" "$@"
  cmake --build "$src/_build"
  cmake --install "$src/_build"
}
