# Building the Aether package-manager chain

This directory records the pinned sources and the exact build recipe used for
the package-manager chain shipped in Aether 0.3.3. The chain is built inside a
scratch copy of `apt-root` so that the real image is only touched once real
`.deb` packages exist.

## Prerequisites

The scratch chroot already contains Aether's source-built toolchain: GCC 16.2,
CMake 4.4.2, Meson 1.12, Ninja, Qt 6.11.2, KF6 6.29, Perl and the usual build
dependencies. `/proc` and `/dev` are bind-mounted into the chroot. No distro
binary package is installed; the toolchain was built by the main image build.

The scratch tree used for this build was `/build/chain`:

```text
/build/chain/tarballs   pinned source archives from sources.lock
/build/chain/src        extracted sources
/build/chain/build-*    out-of-tree build directories
/build/chain/logs       one log per step
```

## Sources

Download every entry in [`sources.lock`](sources.lock) and verify the SHA-256
before extracting. The lock records the URL and digest that were actually used;
do not substitute a newer release. Entries 1–6 (xxhash, bdb, triehash, libmd,
dpkg and apt) are consumed by `build-chain.sh`; entries 7–13 belong to the
store chain documented below.

## Order

Build in this order; each step installs into `/usr` inside the chroot and runs
`ldconfig`. The base six are automated by [`build-chain.sh`](build-chain.sh),
which is the authoritative recipe:

```sh
AETHER_CHAIN_ROOT=/build/chain AETHER_CHAIN_JOBS="$(nproc)" \
  bash build/apt/chain/build-chain.sh
```

It verifies every archive against `sources.lock`, applies the BDB
`-fpermissive` flag, patches dpkg's `lib/dpkg/log.c`, and configures apt with
`-DCMAKE_INSTALL_LIBDIR=lib`. The equivalent commands, for review only, are:

```sh
# 1. xxHash 0.8.2 (its Makefile installs the header apt needs)
cd xxHash-0.8.2
make -j16 PREFIX=/usr && make install PREFIX=/usr && ldconfig

# 2. Berkeley DB 5.3.28 (GCC 16 needs -fpermissive for its K&R probes)
cd db-5.3.28/build_unix
CC="gcc -fpermissive" ../dist/configure --prefix=/usr --enable-shared \
    --disable-static --disable-cxx --disable-tcl --disable-debug \
    --disable-compat185
make -j16 && make install && ldconfig

# 3. triehash 0.3 (build-time only; install triehash.pl as /usr/bin/triehash)
install -Dm755 triehash.pl /usr/bin/triehash

# 4. libmd 1.1.0
./configure --prefix=/usr --disable-static
make -j16 && make install && ldconfig

# 5. dpkg 1.23.11
#    Patch lib/dpkg/log.c to #include <stdlib.h> (GCC 16 rejects the implicit
#    declaration of free()).
./configure --prefix=/usr --sysconfdir=/etc --localstatedir=/var \
    --runstatedir=/run --with-libmd --disable-dselect \
    --without-libselinux --disable-nls
make -j16 && make install && ldconfig

# 6. apt 3.3.3 (force libdir=lib; lib64 breaks pkg-config and the image layout)
cmake -S apt-3.3.3 -B build-apt -DCMAKE_INSTALL_PREFIX=/usr \
      -DCMAKE_INSTALL_LIBDIR=lib -DCMAKE_BUILD_TYPE=Release \
      -DUSE_NLS=OFF -DWITH_DOC=OFF -DWITH_TESTS=OFF \
      -DWITH_HEGEL_TESTS=OFF -DREQUIRE_MERGED_USR=ON
cmake --build build-apt -j16 && cmake --install build-apt && ldconfig
```

Then the desktop/store side, using the exact flags from the build scripts:

```sh
# libyaml 0.2.5
./configure --prefix=/usr --disable-static && make -j16 && make install && ldconfig

# libxmlb 0.3.29
meson setup build-libxmlb --prefix=/usr -Dgtkdoc=false -Dintrospection=false \
      -Dtests=false -Dstemmer=false
meson compile -C build-libxmlb && meson install -C build-libxmlb && ldconfig

# jansson 2.15.1
cmake -S . -B build-jansson -DCMAKE_INSTALL_PREFIX=/usr \
      -DJANSSON_BUILD_DOCS=OFF -DJANSSON_BUILD_SHARED_LIBS=ON -DCMAKE_BUILD_TYPE=Release
cmake --build build-jansson -j16 && cmake --install build-jansson && ldconfig

# AppStream 1.0.5 — its build-time appstreamcli needs the build libraries
meson setup build-appstream --prefix=/usr -Dqt=true -Dqt-versions=6 -Dgir=false \
      -Ddocs=false -Dapidocs=false -Dvapi=false -Dstemming=false -Dsystemd=false \
      -Dcompose=false -Dapt-support=false
LD_LIBRARY_PATH="$PWD/build-appstream/src:$PWD/build-appstream/qt" \
      meson compile -C build-appstream
LD_LIBRARY_PATH="$PWD/build-appstream/src:$PWD/build-appstream/qt" \
      meson install -C build-appstream
ldconfig

# PackageKit 1.4.0 with the apt backend
meson setup build-packagekit --prefix=/usr --libdir=lib -Dpackaging_backend=apt \
      -Dsystemd=false -Doffline_update=false -Delogind=false \
      -Dgobject_introspection=false -Dbash_completion=false \
      -Dgstreamer_plugin=false -Dgtk_module=false -Dcron=false \
      -Dpython_backend=false -Dman_pages=false -Dgtk_doc=false -Ddaemon_tests=false
meson compile -C build-packagekit && meson install -C build-packagekit && ldconfig

# PackageKit-Qt 1.1.4
cmake -S . -B build-pkqt -DCMAKE_INSTALL_PREFIX=/usr \
      -DCMAKE_INSTALL_LIBDIR=lib -DCMAKE_BUILD_TYPE=Release -DMAINTAINER=OFF
cmake --build build-pkqt -j16 && cmake --install build-pkqt && ldconfig

# plasma-discover 6.7.4
cmake -S . -B build-discover -DCMAKE_INSTALL_PREFIX=/usr \
      -DCMAKE_INSTALL_LIBDIR=lib -DCMAKE_BUILD_TYPE=Release \
      -DWITH_KCM=ON -DWITH_NOTIFIER=ON \
      -DCOMPILER_HAS_HIDDEN_VISIBILITY=TRUE \
      -DCOMPILER_HAS_HIDDEN_INLINE_VISIBILITY=TRUE
cmake --build build-discover -j16 && cmake --install build-discover && ldconfig
```

## Packaging

The chain was packaged per component by `package-chain.py` (the script used for
this build lives outside the repository; its rules are simple):

1. snapshot the file list before a build;
2. snapshot it again after `make install`;
3. assign new files to a component package;
4. build a `.deb` with `dpkg-deb --build --root-owner-group`, version
   `<upstream>-1aether1`;
5. install the `.deb` into the real `apt-root` with
   `dpkg --root=/opt/aether/build/apt-root -i --force-depends`.

The `apt` package additionally ships:

```text
/etc/apt/sources.list        comment-only, no repository
/etc/apt/sources.list.d/     empty
/etc/apt/preferences.d/      empty
```

These remove apt's startup warnings and make the no-repository policy explicit.

## Verification

After installation:

```sh
chroot /opt/aether/build/apt-root dpkg --audit
chroot /opt/aether/build/apt-root dpkg-query -f '${Package}\n' -W | wc -l
chroot /opt/aether/build/apt-root apt-get check
chroot /opt/aether/build/apt-root apt-cache stats
```

Then rebuild the ownership manifest and run the migration gate before building
the ISO. The exact commands are in
[`docs/package-manager.md`](../../../docs/package-manager.md).
