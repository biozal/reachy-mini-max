#!/bin/zsh
# Build MaxMonitor.app (needs only the Xcode command-line tools).
#   ./build_app.sh            → build/MaxMonitor.app
#   ./build_app.sh --install  → also copy it to ~/Applications
set -e
cd "$(dirname "$0")"
# SwiftUI's macros (@State, @Observable) ship with Xcode, not the command-line tools:
# use Xcode's toolchain when it's installed, without changing xcode-select.
if [[ -z "$DEVELOPER_DIR" && -d /Applications/Xcode.app ]]; then
  export DEVELOPER_DIR=/Applications/Xcode.app/Contents/Developer
fi
swift build -c release
APP=build/MaxMonitor.app
rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
cp "$(swift build -c release --show-bin-path)/MaxMonitor" "$APP/Contents/MacOS/MaxMonitor"
cp Icon/AppIcon.icns "$APP/Contents/Resources/AppIcon.icns"     # regenerate with Icon/make_icon.sh
cat > "$APP/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key><string>Max Monitor</string>
  <key>CFBundleDisplayName</key><string>Max Monitor</string>
  <key>CFBundleIdentifier</key><string>io.github.biozal.maxmonitor</string>
  <key>CFBundleExecutable</key><string>MaxMonitor</string>
  <key>CFBundleIconFile</key><string>AppIcon</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>1.0</string>
  <key>CFBundleVersion</key><string>1</string>
  <key>LSMinimumSystemVersion</key><string>14.0</string>
  <key>NSHighResolutionCapable</key><true/>
  <key>NSAppTransportSecurity</key>
  <dict><key>NSAllowsLocalNetworking</key><true/></dict>
</dict>
</plist>
PLIST
codesign --force --sign - "$APP" >/dev/null   # ad-hoc signature so macOS will run it
echo "Built $PWD/$APP"
if [[ "$1" == "--install" ]]; then
  mkdir -p ~/Applications && rm -rf ~/Applications/MaxMonitor.app && cp -R "$APP" ~/Applications/
  echo "Installed to ~/Applications/MaxMonitor.app"
fi
