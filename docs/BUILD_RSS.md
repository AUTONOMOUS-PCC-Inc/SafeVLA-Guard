# How the RSS-enabled CARLA egg was built (reconstructed from disk evidence)

The env's pip `carla` has **no** RSS. The RSS-enabled client egg used by this PoC is:
`/home/ubuntu/carla-src/PythonAPI/carla/dist/carla-0.9.15-py3.8-linux-x86_64.egg`
(activate via `PYTHONPATH`, see REPRODUCE.md). Built **client-only (no UE4 editor)** with the
**system clang/llvm-14** toolchain. Source tree: `/home/ubuntu/carla-src` (CARLA 0.9.15).
Evidence: `carla-src/{setup_build,rss_libcarla,rss_pythonapi}.log` (all "Success"),
`carla-src/Util/BuildTools/Setup.sh.orig` (pre-patch backup), `carla-src/Build/ad-rss-4.4.3/`.

## 1. Patch Setup.sh — UE4 bundled clang-10 → system clang-14 / libc++-14
(`Util/BuildTools/Setup.sh`; diff vs `Setup.sh.orig`)
- `CC=/usr/bin/clang`, `CXX=/usr/bin/clang++`, `PATH` unchanged (drop UE4 clang-10 path)
- `LLVM_INCLUDE=/usr/lib/llvm-14/include/c++/v1`, `LLVM_LIBPATH=/usr/lib/llvm-14/lib`
- `UNREAL_HOSTED_CFLAGS=""` (no UE4 sysroot), `BOOST_TOOLSET=clang`
- Boost URL → `https://archives.boost.io/release/...` + gzip validation; libpng URL → SF mirror

## 2. ad-rss-lib 4.4.3 (`Util/BuildTools/Ad-rss.sh --python-version=3.8`)
colcon workspace pinning: `intel/ad-rss-lib v4.4.3`, `gabime/spdlog v1.7.0`,
`carla-simulator/map v2.4.5_hotfix`. cmake-args: `-DBUILD_PYTHON_BINDING=ON
-DCMAKE_POSITION_INDEPENDENT_CODE=ON -DBUILD_SHARED_LIBS=OFF -DDISABLE_WARNINGS_AS_ERRORS=ON`.
clang major auto-detected (→ clang-14). Output: `Build/ad-rss-4.4.3/install/`.

## 3. LibCarla client RSS variant (`BuildLibCarla.sh --rss`)
`ClientRSS` variant: `-DBUILD_RSS_VARIANT=ON -DADRSS_INSTALL_DIR=<build>/ad-rss-4.4.3/install`.
Output: `PythonAPI/carla/dependencies/lib/libcarla_client_rss.a`.

## 4. PythonAPI egg (`BuildPythonAPI.sh --rss --python-version=3.8`)
Output: `PythonAPI/carla/dist/carla-0.9.15-py3.8-linux-x86_64.egg` (RssSensor + RssRestrictor).

## Top-level (equivalent)
```bash
cd ~/carla-src
make setup                                  # runs the patched Setup.sh
Util/BuildTools/Ad-rss.sh --python-version=3.8
make PythonAPI ARGS="--rss --python-version=3.8"   # LibCarla client RSS + egg
```
Key point: the Setup.sh patch exists because this is a **client-only RSS build without UE4**, so
it must use the system clang-14/libc++ instead of UE4's bundled clang-10 toolchain.
