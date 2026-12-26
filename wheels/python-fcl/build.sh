#!/bin/bash
set -eu
source "$(dirname "$0")/../_cpp.sh"
fetch https://github.com/danfis/libccd/archive/refs/tags/v2.1.tar.gz 542b6c47f522d581fbf39e51df32c7d1256ac0c626e7c2b41f1040d4b9d50d1e
cm "$dir" -DBUILD_TESTING=OFF -DLIBM_LIBRARY="$sdk/share/wasi-sysroot/lib/wasm32-wasip2/libm.a" -DENABLE_DOUBLE_PRECISION=ON -DBUILD_DOCUMENTATION=OFF
fetch https://gitlab.com/libeigen/eigen/-/archive/3.4.0/eigen-3.4.0.tar.gz 8586084f71f9bde545ee7fa6d00288b264a2b7ac3607b974e54d13e7162c1c72
mkdir -p "$prefix/include/eigen3"; cp -r "$dir/Eigen" "$dir/unsupported" "$prefix/include/eigen3/"
cm "$dir" -DBUILD_TESTING=OFF -DEIGEN_BUILD_DOC=OFF
fetch https://github.com/OctoMap/octomap/archive/refs/tags/v1.10.0.tar.gz 8da2576ec6a0993e8900db7f91083be8682d8397a7be0752c85d1b7dd1b8e992
# octomap's own CMake always makes shared and static libraries of the same name, which clash on WASI: compile it here
oct=$dir/octomap
for lib in octomath:"$oct/src/math/*.cpp" octomap:"$oct/src/*.cpp"; do
  objs=()
  for f in ${lib#*:}; do
    o=$deps/oct_$(basename "$f" .cpp).o
    $CXX $CXXFLAGS $emulated -Dpopen=fopen -Dpclose=fclose -O3 -I"$oct/include" -I"$oct/include/octomap" -c "$f" -o "$o"
    objs+=("$o")
  done
  mkdir -p "$prefix/lib"; "$sdk/bin/llvm-ar" rcs "$prefix/lib/lib${lib%%:*}.a" "${objs[@]}"
done
cp -r "$oct/include/octomap" "$prefix/include/"
mkdir -p "$prefix/share/octomap"
cat > "$prefix/share/octomap/octomap-config.cmake" <<OCT
set(octomap_FOUND TRUE)
set(OCTOMAP_INCLUDE_DIRS "$prefix/include")
set(OCTOMAP_LIBRARIES "$prefix/lib/liboctomap.a;$prefix/lib/liboctomath.a")
set(OCTOMAP_LIBRARY_DIRS "$prefix/lib")
set(OCTOMAP_MAJOR_VERSION 1)
set(OCTOMAP_MINOR_VERSION 10)
set(OCTOMAP_PATCH_VERSION 0)
set(octomap_VERSION 1.10.0)
set(OCTOMAP_VERSION 1.10.0)
OCT
printf 'set(PACKAGE_VERSION 1.10.0)\nset(PACKAGE_VERSION_COMPATIBLE TRUE)\n' > "$prefix/share/octomap/octomap-config-version.cmake"
fetch https://github.com/flexible-collision-library/fcl/archive/refs/tags/0.7.0.tar.gz 90409e940b24045987506a6b239424a4222e2daf648c86dd146cbcb692ebdcbc
cm "$dir" -DFCL_STATIC_LIBRARY=ON -DBUILD_TESTING=OFF -DFCL_WITH_OCTOMAP=ON -DFCL_ENABLE_PROFILING=OFF -DFCL_USE_X64_SSE=OFF -DFCL_HIDE_ALL_SYMBOLS=OFF

# setup.py adds the host's /usr/include and links only fcl and octomap
sed -i 's|^def get_include_dirs():|def get_include_dirs():\n    import numpy\n    return [os.environ["PREFIX"] + "/include", os.environ["PREFIX"] + "/include/eigen3", os.environ["NATIVE_DEPS"] + "/numpy/_core/include"]|; s|^def get_libraries_dir():|def get_libraries_dir():\n    return [os.environ["PREFIX"] + "/lib"]|; s|libraries = \["fcl", "octomap"\]|libraries = ["fcl", "octomap", "octomath", "ccd"]|; s|"-std=c++11"|"-std=c++14"|' setup.py
export PREFIX=$prefix
export CFLAGS="$CFLAGS $emulated -O3" CXXFLAGS="$CXXFLAGS $emulated -O3"  # setup.py adds no optimisation of its own
export LDSHARED="$CXX -shared" LDCXXSHARED="$CXX -shared"
export LDFLAGS="$LDFLAGS $deps/libnoexcept.a $libs"
python -m pip wheel --no-deps --no-build-isolation -v -w "$WHEEL_DIR" .
