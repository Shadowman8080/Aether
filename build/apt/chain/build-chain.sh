#!/usr/bin/env bash
# Build the base Aether package-manager chain from pinned upstream sources.
#
# Order: xxHash -> Berkeley DB -> triehash -> libmd -> dpkg -> apt.
# The script is meant to run as root inside a chroot of the target root
# (Aether's source-built image), because every component installs into that
# root's /usr. It only touches the paths below; it does not attach a package
# repository or install anything from a binary distribution.
#
# Usage:
#   build-chain.sh                 download, verify, build and install
#   build-chain.sh --fetch-only    download and verify sources, then stop
#   build-chain.sh --help
#
# Environment:
#   AETHER_CHAIN_ROOT    work directory (default /build/chain)
#   AETHER_CHAIN_PREFIX  install prefix inside the chroot (default /usr)
#   AETHER_CHAIN_JOBS    parallel build jobs (default: all CPUs)
#   AETHER_CHAIN_LOCK    lock file (default: sources.lock next to this script)
#
# The lock is the only source of versions and digests. Do not replace an
# archive with a locally modified copy: verification will reject it.

set -euo pipefail
export PATH="/usr/sbin:/usr/bin:/sbin:/bin${PATH:+:$PATH}"

readonly SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
readonly LOCK_FILE="${AETHER_CHAIN_LOCK:-${SCRIPT_DIR}/sources.lock}"
readonly ROOT="${AETHER_CHAIN_ROOT:-/build/chain}"
readonly PREFIX="${AETHER_CHAIN_PREFIX:-/usr}"
readonly JOBS="${AETHER_CHAIN_JOBS:-$(getconf _NPROCESSORS_ONLN 2>/dev/null || echo 1)}"
readonly SRC="${ROOT}/src"
readonly TARBALLS="${ROOT}/tarballs"
readonly LOGS="${ROOT}/logs"
readonly BUILDS="${ROOT}/build"
readonly COMPONENTS=(xxhash bdb triehash libmd dpkg apt)

FETCH_ONLY=0

usage() {
    cat <<'EOF'
Build the base Aether package-manager chain from pinned upstream sources.

Usage:
  build-chain.sh                 download, verify, build and install
  build-chain.sh --fetch-only    download and verify sources, then stop
  build-chain.sh --help

Run as root inside a chroot of the target root. Progress and build logs go to
stderr and $AETHER_CHAIN_ROOT/logs; the script does not attach a repository.

Environment:
  AETHER_CHAIN_ROOT    work directory (default /build/chain)
  AETHER_CHAIN_PREFIX  install prefix inside the chroot (default /usr)
  AETHER_CHAIN_JOBS    parallel build jobs (default: all CPUs)
  AETHER_CHAIN_LOCK    lock file (default: sources.lock next to this script)
EOF
}

die() {
    printf 'build-chain: %s\n' "$*" >&2
    exit 1
}

log() {
    printf '==> %s\n' "$*" >&2
}

case "${1:-}" in
    --fetch-only) FETCH_ONLY=1 ;;
    --help|-h) usage; exit 0 ;;
    "") ;;
    *) die "unknown argument: $1 (try --help)" ;;
esac

if (( FETCH_ONLY == 0 )); then
    (( EUID == 0 )) || die "run as root inside the target build chroot"
fi

for tool in awk curl; do
    command -v "$tool" >/dev/null 2>&1 || die "required tool not found: $tool"
done
if (( FETCH_ONLY == 0 )); then
    for tool in tar make gcc g++ cmake ldconfig perl; do
        command -v "$tool" >/dev/null 2>&1 || die "required tool not found: $tool"
    done
fi

[ -r "$LOCK_FILE" ] || die "lock file not found: $LOCK_FILE"
[[ "$JOBS" =~ ^[1-9][0-9]*$ ]] || die "invalid AETHER_CHAIN_JOBS: $JOBS"

mkdir -p "$TARBALLS" "$SRC" "$LOGS" "$BUILDS"

lock_entry() {
    local component=$1 entry
    entry=$(awk -v component="$component" '
        /^[[:space:]]*#/ { next }
        $1 == component {
            if (NF != 4) { exit 2 }
            print $2 "\t" $3 "\t" $4
            found = 1
            exit
        }
        END { if (!found) exit 1 }
    ' "$LOCK_FILE") || die "no valid sources.lock entry for $component"
    printf '%s\n' "$entry"
}

verify_sha256() {
    local file=$1 expected=$2
    if command -v sha256sum >/dev/null 2>&1; then
        printf '%s  %s\n' "$expected" "$file" | sha256sum -c - >/dev/null 2>&1
    else
        printf '%s  %s\n' "$expected" "$file" | shasum -a 256 -c - >/dev/null 2>&1
    fi
}

fetch_source() {
    local component=$1 version=$2 url=$3 digest=$4 archive
    archive="${TARBALLS}/${component}-${url##*/}"

    if [ -f "$archive" ]; then
        if verify_sha256 "$archive" "$digest"; then
            log "cached ${component} ${version} verified"
            printf '%s\n' "$archive"
            return 0
        fi
        log "cached ${component} archive has the wrong digest; downloading again"
        rm -f "$archive"
    fi

    log "downloading ${component} ${version}"
    rm -f "${archive}.part"
    curl --fail --silent --show-error --location --retry 3 \
        --connect-timeout 20 --output "${archive}.part" "$url" \
        || die "download failed: $url"
    verify_sha256 "${archive}.part" "$digest" \
        || { rm -f "${archive}.part"; die "SHA-256 mismatch for ${component} from ${url}"; }
    mv "${archive}.part" "$archive"
    printf '%s\n' "$archive"
}

source_dir() {
    local component=$1 version=$2
    case "$component" in
        xxhash)   printf 'xxHash-%s\n' "$version" ;;
        bdb)      printf 'db-%s\n' "$version" ;;
        triehash) printf 'triehash-%s\n' "$version" ;;
        libmd)    printf 'libmd-%s\n' "$version" ;;
        dpkg)     printf 'dpkg-%s\n' "$version" ;;
        apt)      printf 'apt-%s\n' "$version" ;;
        *)        die "unknown component: $component" ;;
    esac
}

extract_source() {
    local archive=$1 dir=$2
    rm -rf "${SRC:?}/${dir}"
    tar -xf "$archive" -C "$SRC"
    [ -d "${SRC}/${dir}" ] || die "archive did not create ${SRC}/${dir}"
}

run_step() {
    local name=$1
    shift
    local logfile="${LOGS}/${name}.log"
    log "building ${name} (log: ${logfile})"
    if "$@" >>"$logfile" 2>&1; then
        log "${name} installed"
    else
        local rc=$?
        printf 'build-chain: %s failed (exit %s); last lines of %s:\n' \
            "$name" "$rc" "$logfile" >&2
        tail -n 60 "$logfile" >&2
        exit "$rc"
    fi
}

build_xxhash() {
    local dir="${SRC}/xxHash-${XXHASH_VERSION}"
    make -C "$dir" -j"$JOBS" PREFIX="$PREFIX"
    make -C "$dir" install PREFIX="$PREFIX"
    ldconfig
    test -f "${PREFIX}/include/xxhash.h"
    test -e "${PREFIX}/lib/libxxhash.so"
}

build_bdb() {
    local dir="${SRC}/db-${BDB_VERSION}"
    mkdir -p "${dir}/build_unix"
    (
        cd "${dir}/build_unix"
        # GCC 16 rejects the K&R probe functions' implicit int. Without
        # -fpermissive every POSIX mutex probe fails and configure aborts with
        # "Support for FCNTL mutexes was removed in BDB 4.8".
        CC="gcc -fpermissive" ../dist/configure \
            --prefix="$PREFIX" --enable-shared --disable-static \
            --disable-cxx --disable-tcl --disable-debug --disable-compat185
        make -j"$JOBS"
        make install
    )
    ldconfig
    test -f "${PREFIX}/include/db.h"
    test -e "${PREFIX}/lib/libdb-5.3.so"
}

build_triehash() {
    local dir="${SRC}/triehash-${TRIEHASH_VERSION}"
    install -Dm755 "${dir}/triehash.pl" "${PREFIX}/bin/triehash"
    test -x "${PREFIX}/bin/triehash"
}

build_libmd() {
    local dir="${SRC}/libmd-${LIBMD_VERSION}"
    (
        cd "$dir"
        ./configure --prefix="$PREFIX" --disable-static
        make -j"$JOBS"
        make install
    )
    ldconfig
    test -f "${PREFIX}/include/md5.h"
}

build_dpkg() {
    local dir="${SRC}/dpkg-${DPKG_VERSION}"
    # GCC 16 makes an implicit declaration an error. log.c calls free()
    # without including <stdlib.h>; add it before <dpkg/fdio.h>, idempotently.
    if ! grep -q '^#include <stdlib.h>$' "${dir}/lib/dpkg/log.c"; then
        sed -i '0,/#include <dpkg\/fdio.h>/s//#include <stdlib.h>\n#include <dpkg\/fdio.h>/' \
            "${dir}/lib/dpkg/log.c"
    fi
    grep -q '^#include <stdlib.h>$' "${dir}/lib/dpkg/log.c" \
        || die "failed to patch dpkg lib/dpkg/log.c"
    (
        cd "$dir"
        ./configure --prefix="$PREFIX" --sysconfdir=/etc \
            --localstatedir=/var --runstatedir=/run --with-libmd \
            --disable-dselect --without-libselinux --disable-nls
        make -j"$JOBS"
        make install
    )
    ldconfig
    test -x "${PREFIX}/bin/dpkg"
    "${PREFIX}/bin/dpkg" --version | head -n 1
}

build_apt() {
    local dir="${SRC}/apt-${APT_VERSION}"
    local builddir="${BUILDS}/apt"
    local merged=ON
    [ -L /bin ] || merged=OFF

    # apt's CMake defaults to lib64 on this image. Force lib: libapt-pkg,
    # libapt-private and apt-pkg.pc must land in $PREFIX/lib, where pkg-config
    # and the image's loader and packaging expect them.
    rm -rf "$builddir"
    cmake -S "$dir" -B "$builddir" \
        -DCMAKE_INSTALL_PREFIX="$PREFIX" \
        -DCMAKE_INSTALL_LIBDIR=lib \
        -DCMAKE_BUILD_TYPE=Release \
        -DUSE_NLS=OFF -DWITH_DOC=OFF -DWITH_TESTS=OFF \
        -DWITH_HEGEL_TESTS=OFF -DREQUIRE_MERGED_USR="$merged"
    cmake --build "$builddir" -j"$JOBS"
    cmake --install "$builddir"
    ldconfig
    test -x "${PREFIX}/bin/apt-get"
    test -e "${PREFIX}/lib/libapt-pkg.so"
    test -f "${PREFIX}/lib/pkgconfig/apt-pkg.pc"
    "${PREFIX}/bin/apt-get" --version | head -n 1
}

# Download and verify every component first, so a network problem cannot leave
# a half-built chain.
for component in "${COMPONENTS[@]}"; do
    entry=$(lock_entry "$component")
    IFS=$'\t' read -r version url digest <<<"$entry"
    [[ "$digest" =~ ^[0-9a-f]{64}$ ]] || die "invalid SHA-256 for $component"
    [[ "$url" =~ ^https:// ]] || die "non-HTTPS URL for $component"
    archive=$(fetch_source "$component" "$version" "$url" "$digest")
    if (( FETCH_ONLY == 0 )); then
        extract_source "$archive" "$(source_dir "$component" "$version")"
    fi
done

if (( FETCH_ONLY == 1 )); then
    log "all pinned sources fetched and verified; not building (--fetch-only)"
    exit 0
fi

read -r XXHASH_VERSION _ <<<"$(lock_entry xxhash)"
read -r BDB_VERSION _ <<<"$(lock_entry bdb)"
read -r TRIEHASH_VERSION _ <<<"$(lock_entry triehash)"
read -r LIBMD_VERSION _ <<<"$(lock_entry libmd)"
read -r DPKG_VERSION _ <<<"$(lock_entry dpkg)"
read -r APT_VERSION _ <<<"$(lock_entry apt)"
readonly XXHASH_VERSION BDB_VERSION TRIEHASH_VERSION LIBMD_VERSION DPKG_VERSION APT_VERSION

run_step xxhash build_xxhash
run_step bdb build_bdb
run_step triehash build_triehash
run_step libmd build_libmd
run_step dpkg build_dpkg
run_step apt build_apt

log "base package-manager chain complete"
"${PREFIX}/bin/dpkg" --version | head -n 1
"${PREFIX}/bin/apt-get" --version | head -n 1
