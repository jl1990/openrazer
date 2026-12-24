#!/bin/bash
# SPDX-License-Identifier: GPL-2.0-or-later
# Usage: scripts/build-analog-debs.sh OUTPUT_DIR [VERSION]
# Run in a Git checkout with the dependencies in debian/control installed.
set -euo pipefail

if (( $# < 1 || $# > 2 )); then
    echo "Usage: $0 OUTPUT_DIR [VERSION]" >&2
    exit 2
fi
root=$(cd "$(dirname "$0")/.." && pwd)
out=$(realpath -m -- "$1")
cd "$root"
# The timestamp orders snapshots even when the upstream changelog lags stable.
version=${2-3.12.5+git$(git log -1 --format=%ct).analog3.g$(git rev-parse --short=8 HEAD)}
if [[ ! $version =~ ^[0-9]+([.][0-9]+)*([+][a-z0-9]+([.][a-z0-9]+)*)?$ ]]; then
    echo "Invalid snapshot version: $version" >&2
    exit 2
fi
if [[ -e "$out" && ( ! -d "$out" || -n $(ls -A -- "$out") ) ]]; then
    echo "Please use a new or empty output directory." >&2
    exit 2
fi
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
src="$work/openrazer"
mkdir "$src"
# Include local edits, but never caches, ignored settings or the Git database.
git ls-files --cached --others --exclude-standard -z |
    tar --null -T - -cf - | tar -xf - -C "$src"
export SOURCE_DATE_EPOCH=$(git log -1 --format=%ct)
cd "$src"
sed -i "1s/^openrazer ([^)]*)/openrazer ($version)/" debian/changelog

# Synchronize the daemon, Python and DKMS versions in this copy only.
sed -i -E "s/^(DKMS_VER[?]=|PACKAGE_VERSION=\"|#define DRIVER_VERSION \"|    version=\"|__version__ = ')[0-9.]+/\\1$version/" \
    Makefile install_files/dkms/dkms.conf driver/razercommon.h \
    daemon/setup.py daemon/openrazer_daemon/daemon.py \
    pylib/setup.py pylib/openrazer/client/device_manager.py

# Optional offline builds with dh-python and dh-dkms extracted under a shared
# prefix rather than installed. Normal builds retain dpkg's dependency checks.
flags=()
if [[ -n ${DEB_HELPER_PREFIX:-} ]]; then
    test -x "$DEB_HELPER_PREFIX/bin/dh_dkms"
    test -x "$DEB_HELPER_PREFIX/bin/dh_python3"
    export PATH="$DEB_HELPER_PREFIX/bin:$PATH"
    export PERL5LIB="$DEB_HELPER_PREFIX/share/perl5${PERL5LIB:+:$PERL5LIB}"
    export DH_AUTOSCRIPTDIR="$DEB_HELPER_PREFIX/share/debhelper/autoscripts"
    flags+=(-d)
fi
dpkg-buildpackage -us -uc -b "${flags[@]}"
dpkg-deb -x "$work/openrazer-driver-dkms_${version}_all.deb" "$work/dkms"
driver="$work/dkms/usr/src/openrazer-driver-$version"
grep -Fxq "PACKAGE_VERSION=\"$version\"" "$driver/dkms.conf"
grep -Fxq "#define DRIVER_VERSION \"$version\"" "$driver/driver/razercommon.h"

packages=("$work"/*.deb)
for package in "${packages[@]}"; do
    test "$(dpkg-deb -f "$package" Version)" = "$version"
done
mkdir -p -- "$out"
cp -- "${packages[@]}" "$out"
(cd "$out" && sha256sum ./*.deb > SHA256SUMS)
echo "Built openrazer $version in $out"
