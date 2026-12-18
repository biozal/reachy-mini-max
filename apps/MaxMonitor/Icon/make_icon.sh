#!/bin/zsh
# Regenerate AppIcon.icns from draw_icon.swift (only needed after changing the drawing).
set -e
cd "$(dirname "$0")"
tmp=$(mktemp -d)
swift draw_icon.swift "$tmp/icon_1024.png"
set=$tmp/AppIcon.iconset
mkdir -p "$set"
for s in 16 32 128 256 512; do
  sips -z $s $s "$tmp/icon_1024.png" --out "$set/icon_${s}x${s}.png" >/dev/null
  sips -z $((s * 2)) $((s * 2)) "$tmp/icon_1024.png" --out "$set/icon_${s}x${s}@2x.png" >/dev/null
done
iconutil -c icns "$set" -o AppIcon.icns
cp "$tmp/icon_1024.png" AppIcon-1024.png
rm -rf "$tmp"
echo "wrote $PWD/AppIcon.icns"
