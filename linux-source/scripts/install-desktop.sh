#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
BIN_DIR="${HOME}/.local/bin"
APP_DIR="${HOME}/.local/share/applications"
ICON_DIR="${HOME}/.local/share/icons/hicolor/scalable/apps"

BIN_LINK="${BIN_DIR}/daap-simple-linux"
DESKTOP_DEST="${APP_DIR}/io.github.nkgears.DaapSimple.desktop"
ICON_DEST="${ICON_DIR}/daap-simple-linux.svg"

if [[ "${1:-}" == "--uninstall" ]]; then
    rm -f "${BIN_LINK}" "${DESKTOP_DEST}" "${ICON_DEST}"
    command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database "${APP_DIR}" || true
    command -v gtk4-update-icon-cache >/dev/null 2>&1 && gtk4-update-icon-cache -f -t "${HOME}/.local/share/icons/hicolor" || true
    echo "✓ Uninstalled DaapSimple desktop integration."
    exit 0
fi

chmod +x "${ROOT}/daap-simple-linux"
mkdir -p "${BIN_DIR}" "${APP_DIR}" "${ICON_DIR}"

ln -sf "${ROOT}/daap-simple-linux" "${BIN_LINK}"
cp "${ROOT}/data/daap-simple-linux.svg" "${ICON_DEST}"
sed "s|^Exec=.*|Exec=${BIN_LINK}|" "${ROOT}/data/io.github.nkgears.DaapSimple.desktop" > "${DESKTOP_DEST}"

if command -v desktop-file-validate >/dev/null 2>&1; then
    desktop-file-validate "${DESKTOP_DEST}"
fi
if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database "${APP_DIR}" || true
fi
if command -v gtk4-update-icon-cache >/dev/null 2>&1; then
    gtk4-update-icon-cache -f -t "${HOME}/.local/share/icons/hicolor" || true
fi

echo "✓ Installed DaapSimple launcher:"
echo "  Binary : ${BIN_LINK}"
echo "  Icon   : ${ICON_DEST}"
echo "  Desktop: ${DESKTOP_DEST}"
