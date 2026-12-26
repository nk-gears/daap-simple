#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
APP_NAME="DaapSimple"
MIN_MACOS="12.0"
BUILD_RELEASES=false

if [[ "${1:-}" == "--releases" ]]; then
    BUILD_RELEASES=true
fi

cd "${ROOT}"

generate_icon() {
    local out_icns="$1"
    local tmp_dir
    tmp_dir="$(mktemp -d)"
    local tmp_iconset="${tmp_dir}/AppIcon.iconset"
    mkdir -p "${tmp_iconset}"
    swift - "${tmp_iconset}" <<'EOF'
import AppKit
import Foundation

let outDir = URL(fileURLWithPath: CommandLine.arguments[1])
let sizes: [(String, CGFloat)] = [
    ("icon_16x16.png", 16),
    ("icon_16x16@2x.png", 32),
    ("icon_32x32.png", 32),
    ("icon_32x32@2x.png", 64),
    ("icon_128x128.png", 128),
    ("icon_128x128@2x.png", 256),
    ("icon_256x256.png", 256),
    ("icon_256x256@2x.png", 512),
    ("icon_512x512.png", 512),
    ("icon_512x512@2x.png", 1024),
]

for (name, size) in sizes {
    let img = NSImage(size: NSSize(width: size, height: size))
    img.lockFocus()
    let rect = NSRect(x: size * 0.06, y: size * 0.06, width: size * 0.88, height: size * 0.88)
    let path = NSBezierPath(roundedRect: rect, xRadius: size * 0.22, yRadius: size * 0.22)

    let gradient = NSGradient(colors: [
        NSColor(calibratedRed: 0.16, green: 0.48, blue: 0.96, alpha: 1.0),
        NSColor(calibratedRed: 0.42, green: 0.24, blue: 0.90, alpha: 1.0)
    ])!
    gradient.draw(in: path, angle: -45)

    let config = NSImage.SymbolConfiguration(pointSize: size * 0.44, weight: .semibold)
    if let sym = NSImage(systemSymbolName: "music.note.house.fill", accessibilityDescription: nil)?
        .withSymbolConfiguration(config) {
        let tinted = NSImage(size: sym.size)
        tinted.lockFocus()
        NSColor.white.set()
        let symRect = NSRect(origin: .zero, size: sym.size)
        sym.draw(in: symRect)
        symRect.fill(using: .sourceAtop)
        tinted.unlockFocus()

        let drawRect = NSRect(
            x: (size - sym.size.width) / 2,
            y: (size - sym.size.height) / 2,
            width: sym.size.width,
            height: sym.size.height
        )
        tinted.draw(in: drawRect)
    }
    img.unlockFocus()

    if let tiff = img.tiffRepresentation,
       let rep = NSBitmapImageRep(data: tiff),
       let png = rep.representation(using: .png, properties: [:]) {
        try? png.write(to: outDir.appendingPathComponent(name))
    }
}
EOF
    if iconutil -c icns "${tmp_iconset}" -o "${out_icns}" 2>/dev/null; then
        echo "▸ Generated AppIcon.icns"
    fi
    rm -rf "${tmp_dir}"
}

package_app() {
    local bin_path="$1"
    local app_dir="$2"
    local icns_path="$3"

    echo "▸ Assembling ${app_dir}..."
    rm -rf "${app_dir}"
    mkdir -p "${app_dir}/Contents/MacOS" "${app_dir}/Contents/Resources"

    cp "${bin_path}" "${app_dir}/Contents/MacOS/${APP_NAME}"
    chmod +x "${app_dir}/Contents/MacOS/${APP_NAME}"
    printf "APPL????" > "${app_dir}/Contents/PkgInfo"

    if [[ -f "${icns_path}" ]]; then
        cp "${icns_path}" "${app_dir}/Contents/Resources/AppIcon.icns"
    fi

    cat > "${app_dir}/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>CFBundleName</key>
    <string>DaapSimple</string>
    <key>CFBundleDisplayName</key>
    <string>DaapSimple</string>
    <key>CFBundleIdentifier</key>
    <string>com.local.DaapSimple</string>
    <key>CFBundleVersion</key>
    <string>1</string>
    <key>CFBundleShortVersionString</key>
    <string>1.0.0</string>
    <key>CFBundleExecutable</key>
    <string>DaapSimple</string>
    <key>CFBundlePackageType</key>
    <string>APPL</string>
    <key>CFBundleIconFile</key>
    <string>AppIcon</string>
    <key>LSMinimumSystemVersion</key>
    <string>${MIN_MACOS}</string>
    <key>NSHighResolutionCapable</key>
    <true/>
    <key>NSLocalNetworkUsageDescription</key>
    <string>DaapSimple connects to your OwnTone / DAAP music library on your local network.</string>
    <key>NSAppTransportSecurity</key>
    <dict>
        <key>NSAllowsLocalNetworking</key>
        <true/>
        <key>NSAllowsArbitraryLoads</key>
        <true/>
    </dict>
</dict>
</plist>
PLIST

    echo "▸ Ad-hoc codesigning ${app_dir}..."
    codesign --force --deep --sign - "${app_dir}"
}

SHARED_ICNS="$(mktemp -d)/AppIcon.icns"
generate_icon "${SHARED_ICNS}"

if [[ "${BUILD_RELEASES}" == "true" ]]; then
    REL_DIR="${ROOT}/releases"
    mkdir -p "${REL_DIR}"

    echo "▸ Building Apple Silicon (arm64-apple-macosx${MIN_MACOS}) release..."
    swift build -c release --triple "arm64-apple-macosx${MIN_MACOS}"
    ARM_BIN="$(swift build -c release --triple "arm64-apple-macosx${MIN_MACOS}" --show-bin-path)/${APP_NAME}"
    ARM_APP="${REL_DIR}/${APP_NAME}-arm64-macOS12+.app"
    ARM_ZIP="${REL_DIR}/${APP_NAME}-arm64-macOS12+.zip"
    package_app "${ARM_BIN}" "${ARM_APP}" "${SHARED_ICNS}"
    package_app "${ARM_BIN}" "${ROOT}/${APP_NAME}.app" "${SHARED_ICNS}"
    rm -f "${ARM_ZIP}"
    ditto -c -k --sequesterRsrc --keepParent "${ARM_APP}" "${ARM_ZIP}"
    echo "✓ Created ${ARM_ZIP}"

    echo "▸ Building Intel (x86_64-apple-macosx${MIN_MACOS}) release..."
    swift build -c release --triple "x86_64-apple-macosx${MIN_MACOS}"
    X64_BIN="$(swift build -c release --triple "x86_64-apple-macosx${MIN_MACOS}" --show-bin-path)/${APP_NAME}"
    X64_APP="${REL_DIR}/${APP_NAME}-x86_64-macOS12.app"
    X64_ZIP="${REL_DIR}/${APP_NAME}-x86_64-macOS12.zip"
    package_app "${X64_BIN}" "${X64_APP}" "${SHARED_ICNS}"
    rm -f "${X64_ZIP}"
    ditto -c -k --sequesterRsrc --keepParent "${X64_APP}" "${X64_ZIP}"
    echo "✓ Created ${X64_ZIP}"

    echo "▸ Architecture check:"
    file "${ARM_APP}/Contents/MacOS/${APP_NAME}"
    file "${X64_APP}/Contents/MacOS/${APP_NAME}"
else
    echo "▸ Building ${APP_NAME} (release)..."
    swift build -c release
    package_app "${ROOT}/.build/release/${APP_NAME}" "${ROOT}/${APP_NAME}.app" "${SHARED_ICNS}"
    echo "✓ Built ${ROOT}/${APP_NAME}.app"
fi

rm -rf "$(dirname "${SHARED_ICNS}")"
