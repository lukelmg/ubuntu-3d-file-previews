#!/usr/bin/env bash
# Installs GNOME Files 50.2.2 with rotating STEP/STL previews.
# Files goes to /opt/ubuntu-3d-file-previews (prebuilt download, or a source build as fallback).
# Per-user parts (renderer service, settings app, launchers) go in your home folder.
set -euo pipefail

TOTAL=9
STEP=0
DATA="$HOME/.local/share/step-spin"
LOG="$DATA/install.log"
OPT="${OPT_ROOT:-/opt/ubuntu-3d-file-previews}"
RELEASE_URL="${RELEASE_URL:-https://github.com/lukelmg/ubuntu-3d-file-previews/releases/download/v1}"
ASSET="files-ubuntu-26.04-x86_64.tar.gz"
mkdir -p "$DATA"
: > "$LOG"

# run LABEL COMMAND...: runs a command with its output going to the log.
run() {
    shift
    "$@" >>"$LOG" 2>&1
}

say() { STEP=$((STEP + 1)); printf '\n[%d/%d] %s\n' "$STEP" "$TOTAL" "$*"; }
info() { printf '      %s\n' "$*"; }
die() {
    printf '\nInstall FAILED at step %d/%d: %s\n' "$STEP" "$TOTAL" "$*" >&2
    printf 'Full log: %s\nLast lines:\n' "$LOG" >&2
    tail -n 25 "$LOG" >&2
    exit 1
}
trap 'die "unexpected error (line $LINENO)"' ERR

command -v apt-get >/dev/null || die "this installer needs Ubuntu (apt)."
[ "$(id -u)" -ne 0 ] || die "run as your normal user, not root."

REPO="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")" 2>/dev/null && pwd || true)"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
BIN="$DATA/bin"
VENV="$DATA/venv"
UNITS="$HOME/.config/systemd/user"
APPS="$HOME/.local/share/applications"
DBUS="$HOME/.local/share/dbus-1/services"
SCHEMAS="$OPT/share/glib-2.0/schemas"

say "Installing dependencies (asks for your password)"
sudo -n true 2>/dev/null || sudo -v || die "sudo is required to install dependencies"
if [ -z "$REPO" ] || [ ! -f "$REPO/patches/nautilus-step-spin.patch" ]; then
    info "fetching the repository"
    run "installing git" sudo apt-get install -y -qq git || die "could not install git"
    git clone -q --depth 1 https://github.com/lukelmg/ubuntu-3d-file-previews.git "$WORK/repo" \
        || die "could not clone the repository (is it public and are you online?)"
    REPO="$WORK/repo"
fi
run "installing build packages" sudo apt-get install -y -qq \
    git meson ninja-build pkg-config gcc python3-venv python3-gi gir1.2-gtk-4.0 gir1.2-adw-1 \
    blueprint-compiler libgtk-4-dev libadwaita-1-dev libtinysparql-dev libgnome-desktop-4-dev \
    libgnome-autoar-0-dev libglycin-gtk4-2-dev libportal-gtk4-dev libjson-glib-dev libxml2-dev \
    libsoup-3.0-dev libseccomp-dev libgraphene-1.0-dev libzstd-dev libselinux1-dev \
    libsqlite3-dev gsettings-desktop-schemas-dev libappstream-dev libcairo2-dev libglib2.0-bin \
    || die "apt could not install the dependencies (see log)"
info "dependencies ready"

say "Getting GNOME Files"
STAGE="$WORK/stage"
mkdir -p "$STAGE"
PREBUILT=no
if grep -q '^VERSION_ID="26.04"' /etc/os-release && [ "$(uname -m)" = x86_64 ] \
    && curl -fsSL "$RELEASE_URL/$ASSET" -o "$WORK/$ASSET" \
    && curl -fsSL "$RELEASE_URL/$ASSET.sha256" -o "$WORK/$ASSET.sha256" \
    && (cd "$WORK" && sha256sum -c "$ASSET.sha256" >>"$LOG" 2>&1) \
    && mkdir -p "$STAGE$OPT" && tar -xzf "$WORK/$ASSET" -C "$STAGE$OPT" >>"$LOG" 2>&1; then
    PREBUILT=yes
    info "using the prebuilt download (no compile needed)"
else
    info "no prebuilt download for this system; building from source (10-20 minutes)"
    run "downloading GNOME Files source" git clone -q --depth 1 --branch 50.2.2 https://github.com/GNOME/nautilus.git "$WORK/files" \
        || die "could not download GNOME Files 50.2.2 from GitHub"
    git -C "$WORK/files" apply "$REPO/patches/nautilus-step-spin.patch" >>"$LOG" 2>&1 \
        || die "the step-spin patch does not apply to GNOME Files 50.2.2"
    run "configuring the build" meson setup "$WORK/files" "$WORK/files/build" --prefix="$OPT" -Dextensions=false -Dintrospection=false \
        -Ddocs=false -Dtests=none -Dcloudproviders=disabled -Dselinux=enabled --buildtype=release \
        || die "meson setup failed"
    meson compile -C "$WORK/files/build" -j "$(nproc)" 2>&1 | tee -a "$LOG" | awk '
        /^\[[0-9]+\/[0-9]+\]/ {
            match($1, /[0-9]+\/[0-9]+/)
            split(substr($1, RSTART, RLENGTH), a, "/")
            if (a[1] % 10 == 0 || a[1] == a[2]) { printf "      compiled %s of %s files\n", a[1], a[2]; fflush() }
        }'
    [ "${PIPESTATUS[0]}" -eq 0 ] || die "compiling Files failed"
    run "installing Files into staging" meson install -C "$WORK/files/build" --destdir "$STAGE" || die "installing Files failed"
fi
[ -x "$STAGE$OPT/bin/nautilus" ] || die "the Files download is incomplete"
info "Files ready"

say "Installing Files to $OPT (asks for your password)"
sudo rm -rf "$OPT"
sudo mkdir -p "$(dirname "$OPT")"
sudo cp -a "$STAGE$OPT" "$OPT"
sudo cp "$REPO/schema/io.github.lukelmg.StepSpin.gschema.xml" "$SCHEMAS/"
sudo glib-compile-schemas "$SCHEMAS" >>"$LOG" 2>&1 || die "settings schema did not compile"
info "installed (prebuilt: $PREBUILT)"

say "Installing the renderer (downloads several hundred MB the first time)"
mkdir -p "$BIN" "$UNITS" "$APPS" "$DBUS"
cp "$REPO/renderer/viewer.py" "$REPO/renderer/render-service.py" "$DATA/"
python3 -m venv --system-site-packages "$VENV" >>"$LOG" 2>&1 || die "could not create the Python environment"
run "installing renderer packages" "$VENV/bin/pip" install --timeout 60 --retries 5 --progress-bar off \
    -r "$REPO/renderer/requirements.txt" || die "renderer packages did not install (see log)"
{ grep -E "^Successfully installed" "$LOG" || true; } | tail -n 1 | sed 's/^/      /'
"$VENV/bin/python" -c "import vtk, OCP, numpy, zstandard" >>"$LOG" 2>&1 \
    || die "renderer packages did not install (see log)"
sed -e "s|@VENV@|$VENV|g" -e "s|@DATA@|$DATA|g" \
    "$REPO/systemd/step-spin-render.service.in" > "$UNITS/step-spin-render.service"
info "renderer installed"

say "Creating launchers"
cat > "$BIN/nautilus" <<EOF2
#!/bin/sh
export GSETTINGS_SCHEMA_DIR=$SCHEMAS
exec $OPT/bin/nautilus "\$@"
EOF2
cp "$REPO/settings/step-spin-settings" "$BIN/step-spin-settings.py"
cat > "$BIN/step-spin-settings" <<EOF2
#!/bin/sh
export GSETTINGS_SCHEMA_DIR=$SCHEMAS
exec /usr/bin/python3 $BIN/step-spin-settings.py "\$@"
EOF2
chmod +x "$BIN/nautilus" "$BIN/step-spin-settings" "$BIN/step-spin-settings.py"
sed "s|@BIN@|$BIN|g" "$REPO/settings/io.github.lukelmg.StepSpin.Settings.desktop" \
    > "$APPS/io.github.lukelmg.StepSpin.Settings.desktop"
sed -e "s|^Exec=nautilus|Exec=$BIN/nautilus|" /usr/share/applications/org.gnome.Nautilus.desktop \
    > "$APPS/org.gnome.Nautilus.desktop"
for file in org.gnome.Nautilus.service org.freedesktop.FileManager1.service; do
    [ -f "/usr/share/dbus-1/services/$file" ] && \
        sed -e "s|^Exec=/usr/bin/nautilus|Exec=$BIN/nautilus|" "/usr/share/dbus-1/services/$file" > "$DBUS/$file"
done
update-desktop-database "$APPS" >>"$LOG" 2>&1 || true
# The running session bus only reads service folders at login, so make it reread them now,
# and quit the stock Files so the next launch goes through the patched build.
gdbus call --session --dest org.freedesktop.DBus --object-path /org/freedesktop/DBus \
    --method org.freedesktop.DBus.ReloadConfig >>"$LOG" 2>&1 \
    || info "could not reload the session bus; log out and back in if Files is not replaced"
/usr/bin/nautilus -q >>"$LOG" 2>&1 || true
info "launchers written"

say "Starting the renderer service"
systemctl --user daemon-reload >>"$LOG" 2>&1 || die "systemd user session is not available"
systemctl --user enable --now step-spin-render.service >>"$LOG" 2>&1 || die "could not start the renderer service"
sleep 2
systemctl --user is-active --quiet step-spin-render.service || die "renderer service is not running (see: journalctl --user -u step-spin-render)"
info "renderer service running"

say "Self-test: rendering a test model"
TEST="$WORK/test.stl"
cat > "$TEST" <<'EOF2'
solid cube
facet normal 0 0 1
 outer loop
  vertex 0 0 1
  vertex 1 0 1
  vertex 1 1 1
 endloop
endfacet
facet normal 0 0 1
 outer loop
  vertex 0 0 1
  vertex 1 1 1
  vertex 0 1 1
 endloop
endfacet
endsolid cube
EOF2
GSETTINGS_SCHEMA_DIR="$SCHEMAS" "$VENV/bin/python" "$DATA/render-service.py" "$TEST" \
    --output "$WORK/test.stpz" >>"$LOG" 2>&1 || die "the test model did not render (see log)"
[ "$(head -c 8 "$WORK/test.stpz")" = "STPATL04" ] || die "the rendered preview file is invalid"
info "test model rendered correctly"

say "Checking the install"
[ -x "$OPT/bin/nautilus" ] || die "Files binary is missing"
[ -x "$BIN/nautilus" ] || die "launcher is missing"
# Start Files the way a click does (through D-Bus) and confirm it runs the patched build.
gdbus call --session --dest org.freedesktop.DBus --object-path /org/freedesktop/DBus \
    --method org.freedesktop.DBus.StartServiceByName org.gnome.Nautilus 0 >>"$LOG" 2>&1 || true
sleep 2
PID=$(gdbus call --session --dest org.freedesktop.DBus --object-path /org/freedesktop/DBus \
    --method org.freedesktop.DBus.GetConnectionUnixProcessID org.gnome.Nautilus 2>>"$LOG" | sed -E 's/.*uint32 ([0-9]+).*/\1/')
[ -n "$PID" ] || die "Files did not start over D-Bus (is a desktop session running?)"
EXE=$(readlink "/proc/$PID/exe" 2>/dev/null || true)
"$OPT/bin/nautilus" -q >>"$LOG" 2>&1 || true
case "$EXE" in
    "$OPT"/*) info "clicking Files starts the patched build" ;;
    *) die "D-Bus starts $EXE instead of the patched Files; log out and back in, then rerun" ;;
esac
GSETTINGS_SCHEMA_DIR="$SCHEMAS" gsettings get io.github.lukelmg.StepSpin enabled >>"$LOG" 2>&1 \
    || die "settings schema is not visible to Files"
info "all checks passed"

printf '\nInstalled and working.\n'
cat <<EOF2

Next steps:
  1. Quit any open Files windows, then run:  $BIN/nautilus -q
  2. Open Files again. Folders with .step, .stp or .stl files show rotating previews.
  3. Settings: "ubuntu-3d-file-previews" in the app menu, or $BIN/step-spin-settings
  Full log: $LOG
EOF2
