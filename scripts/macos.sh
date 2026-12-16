#!/bin/sh
# Build a project window or an independently installable source launcher.
set -eu
cd "$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)"
mkdir -p .work/SwiftModules dist
stage=$(mktemp -d "$PWD/.work/mac-build.XXXXXX")
case "$1" in
  project) project=true; dest="dist/Event Lens.app" ;;
  portable) project=false; dest="$stage/macOS/Event Lens.app" ;;
  *) echo "Choose project or portable"; exit 1 ;;
esac
export CLANG_MODULE_CACHE_PATH="$PWD/.work/SwiftModules"
mkdir -p "$dest/Contents/MacOS" "$dest/Contents/Resources"
xcrun swiftc -swift-version 5 -module-cache-path "$CLANG_MODULE_CACHE_PATH" native/icon.swift -o "$stage/make-icon"
"$stage/make-icon" "$dest/Contents/Resources/AppIcon.icns"
exe="$dest/Contents/MacOS/EventLens"
if [ "$project" = true ]; then
  xcrun swiftc -swift-version 5 -module-cache-path "$CLANG_MODULE_CACHE_PATH" -target "$(uname -m)-apple-macosx13.0" native/main.swift -o "$exe"
else
  for arch in arm64 x86_64; do
    xcrun swiftc -swift-version 5 -module-cache-path "$CLANG_MODULE_CACHE_PATH" -target "$arch-apple-macosx13.0" -O native/main.swift -o "$stage/EventLens-$arch"
  done
  xcrun lipo -create "$stage/EventLens-arm64" "$stage/EventLens-x86_64" -output "$exe"
  xcrun strip -S -x "$exe"
  folder="$dest/Contents/Resources/engine"
  mkdir -p "$folder"
  git archive HEAD eventlens install.sh pyproject.toml LICENSE README.md | tar -xf - -C "$folder"
fi
build=$(git rev-list --count HEAD)
revision=$(git rev-parse --short=12 HEAD)
cat > "$dest/Contents/Info.plist" <<END
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundleName</key><string>Event Lens</string>
<key>CFBundleIdentifier</key><string>org.eventlens.local</string>
<key>CFBundleExecutable</key><string>EventLens</string>
<key>CFBundleIconFile</key><string>AppIcon</string>
<key>CFBundleVersion</key><string>$build</string>
<key>CFBundleShortVersionString</key><string>0.1.0</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>LSMinimumSystemVersion</key><string>13.0</string>
<key>EventLensSourceRevision</key><string>$revision</string>
<key>EventLensInProject</key><$project/>
<key>NSCameraUsageDescription</key><string>Use the camera only for a live rule you preview and start.</string>
<key>NSMicrophoneUsageDescription</key><string>Use microphone audio only for the active rule you start.</string>
</dict></plist>
END
plutil -lint "$dest/Contents/Info.plist"
# Seal the generated bundle in a fresh staging directory. File providers
# may attach Finder metadata while files are being written in Documents.
python3 scripts/seal_macos.py "$dest"
if [ "$project" = true ]; then
  echo "$dest"
else
  mkdir -p dist/macOS
  cp "$stage/macOS/Event-Lens-macOS.zip" dist/macOS/
  echo 'dist/macOS/Event-Lens-macOS.zip'
fi
