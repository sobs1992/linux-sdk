#!/bin/sh
# Buildroot post-build hook shared by all boards.
#   $1     target dir
#   $2...  extra login consoles, "tty[:baud]" (BR2_ROOTFS_POST_SCRIPT_ARGS),
#          e.g. "tty1" for the display next to the serial getty
# The /boot fstab entry is added by scripts/mkimage.sh, which knows the layout.
# SSH public keys from board/common/buildroot/authorized_keys (local, not in
# git) go to /root/.ssh: root has no password, and dropbear refuses empty ones.
set -e
TARGET_DIR="$1"
shift

# What this image is, for reports and updates: /etc/sdk-release with the
# firmware (BASE_DIR is output/<fw>/buildroot), the day it was built and
# the SDK's and bare_app's commits ("-dirty": with changes not committed)
# and the build number (docs/boards/ogu.md, "Сборка и установка обновления"):
# the count of the SDK's commits, the same on any computer for the same
# commit, growing with every commit (a bare_app change comes in by the
# submodule's commit in the SDK); "-dirty" as the SDK's. A history that is
# not whole (a shallow clone) or no git: no BUILD line, never a made-up one
# ("make update" refuses such a system)
SDK_DIR="$(cd "$(dirname "$0")/../../.." && pwd)"
ver() {
	git -C "$1" describe --always --dirty --abbrev=7 2>/dev/null || echo unknown
}
sdk=$(ver "$SDK_DIR")
build=
if [ "$(git -C "$SDK_DIR" rev-parse --is-shallow-repository 2>/dev/null)" = false ]; then
	build=$(git -C "$SDK_DIR" rev-list --count HEAD 2>/dev/null) || build=
	case $build in ''|*[!0-9]*) build= ;; esac
	case $sdk in *-dirty) [ -z "$build" ] || build=$build-dirty ;; esac
fi
[ -n "$build" ] || echo "post-build: no build number: the SDK's git history is not whole" \
	"(git fetch --unshallow) or not a git tree; /etc/sdk-release has no BUILD" >&2
cat > "$TARGET_DIR/etc/sdk-release" <<-END
	FIRMWARE=$(basename "$(dirname "${BASE_DIR:-unknown/x}")")
	BUILT=$(date +%Y-%m-%d)
	SDK=$sdk
	BARE_APP=$(ver "$SDK_DIR/apps/bare_app")
END
[ -z "$build" ] || echo "BUILD=$build" >> "$TARGET_DIR/etc/sdk-release"

# The site's server (/usr/lib/bare-web/bare_web.py) is imported by its tests
# on the PC straight from the overlay, which leaves a __pycache__ there that
# the overlay then copies in: an old compiled form, differing from one unit
# to another (the source's mtime is in it). The server compiles its own on
# the first start (/usr/sbin/bare-web), so none goes into the image.
rm -rf "$TARGET_DIR/usr/lib/bare-web/__pycache__"

KEYS="$(dirname "$0")/authorized_keys"
if [ -f "$KEYS" ]; then
	echo "Adding SSH keys from $KEYS"
	install -d -m 700 "$TARGET_DIR/root/.ssh"
	install -m 600 "$KEYS" "$TARGET_DIR/root/.ssh/authorized_keys"
fi

for spec; do
	tty=${spec%%:*}
	baud=${spec#*:}; [ "$baud" != "$spec" ] || baud=0
	grep -q "^$tty::" "$TARGET_DIR/etc/inittab" || \
		sed -i "/# GENERIC_SERIAL\$/a $tty::respawn:/sbin/getty -L $tty $baud linux" "$TARGET_DIR/etc/inittab"
done
