#!/bin/bash
set -eu
source "$(dirname "$0")/../_cpp.sh"
args=(
  "${cmake_args[@]}"
  -DCMAKE_PROJECT_INCLUDE="$deps/project.cmake"
  -DCMAKE_MODULE_LINKER_FLAGS="-L$SYSROOT/lib -lpython3.14 $deps/libnoexcept.a $libs"
  -DMANIFOLD_PAR=OFF -DMANIFOLD_USE_BUILTIN_TBB=OFF -DMANIFOLD_TEST=OFF -DMANIFOLD_CBIND=OFF -DMANIFOLD_PYBIND=ON -DMANIFOLD_PYBIND_STUBGEN=OFF
  -DPython_EXECUTABLE="$(command -v python)" -DPython_INCLUDE_DIR="$SYSROOT/include/python3.14"
  -Dnanobind_DIR="$(python -m nanobind --cmake_dir)"
  -DPython_SOABI=cpython-314-wasm32-wasi -DNB_SUFFIX=.cpython-314-wasm32-wasi.so
)
flags=()
for a in "${args[@]}"; do
  case $a in -DCMAKE_INSTALL_PREFIX=*|-DCMAKE_FIND_ROOT_PATH=*|-DCMAKE_PREFIX_PATH=*) continue ;; esac
  flags+=("-Ccmake.args=$a")
done
flags+=("-Ccmake.args=-DCMAKE_CXX_FLAGS=-fPIC $emulated -Wno-c++11-narrowing")
sed -i 's/ LTO / NOSTRIP /' bindings/python/CMakeLists.txt
sed -i 's/if(MANIFOLD_PYBIND_STUBGEN)/if(FALSE)/' bindings/python/CMakeLists.txt
unset CC CXX CFLAGS CXXFLAGS LDFLAGS LDSHARED
CMAKE_GENERATOR=Ninja python -m pip wheel --no-deps --no-build-isolation -v -w "$WHEEL_DIR" . -Cinstall.strip=false "${flags[@]}"
