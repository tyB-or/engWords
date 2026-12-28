#!/bin/zsh
# 打包 Mac 应用（M 系列芯片）。需要 Xcode 命令行工具，以及装了 PyInstaller 的 Python：
#   python3 -m pip install pyinstaller && zsh packaging/build-mac.sh
# 用别的 Python：PYTHON=/路径/python3 zsh packaging/build-mac.sh
set -e
cd ${0:A:h:h}
PY=${PYTHON:-python3}; VER=${VERSION:-1.1.0}; MIN=13.0
W=build/mac; APP=dist/词根拼词.app; DMG=dist/engWords-$VER-mac-arm64.dmg
[[ $(uname -m) = arm64 ]] || { echo "要在 M 系列芯片的 Mac 上打包"; exit 1 }
rm -rf $W $APP $DMG; mkdir -p $W dist

$PY -m PyInstaller --noconfirm --clean --log-level WARN --onedir --name engwords-server --target-arch arm64 \
  --distpath $W --workpath $W/work --specpath $W --add-data $PWD/web:web --add-data $PWD/words:words \
  --exclude-module tkinter server.py & jobs_=($!)
swiftc -O -target arm64-apple-macos$MIN packaging/main.swift -o $W/engWords & jobs_+=($!)
{ swiftc packaging/icon.swift -o $W/icon && $W/icon $W/icon.iconset && iconutil -c icns $W/icon.iconset -o $W/icon.icns } & jobs_+=($!)
for j in $jobs_; do wait $j; done

mkdir -p $APP/Contents/{MacOS,Resources}
cp $W/engWords $APP/Contents/MacOS/; cp $W/icon.icns $APP/Contents/Resources/
cp -R $W/engwords-server $APP/Contents/Resources/server
cp LICENSE 第三方授权.md $APP/Contents/Resources/
cat > $APP/Contents/Info.plist <<P
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundleName</key><string>词根拼词</string>
<key>CFBundleDisplayName</key><string>词根拼词</string>
<key>CFBundleIdentifier</key><string>io.github.tyb-or.engwords</string>
<key>CFBundleExecutable</key><string>engWords</string>
<key>CFBundleIconFile</key><string>icon</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>CFBundleShortVersionString</key><string>$VER</string>
<key>CFBundleVersion</key><string>$VER</string>
<key>CFBundleDevelopmentRegion</key><string>zh-Hans</string>
<key>LSMinimumSystemVersion</key><string>$MIN</string>
<key>LSApplicationCategoryType</key><string>public.app-category.education</string>
<key>NSHighResolutionCapable</key><true/>
<key>NSAppTransportSecurity</key><dict><key>NSAllowsLocalNetworking</key><true/></dict>
<key>NSLocalNetworkUsageDescription</key><string>打开手机访问后，同一 Wi-Fi 里的手机要连到这台电脑。</string>
</dict></plist>
P
xattr -cr $APP
codesign --force --deep --sign - $APP
codesign --verify --deep --strict $APP

mkdir $W/dmg; cp -R $APP $W/dmg/; ln -s /Applications $W/dmg/应用程序
hdiutil create -quiet -volname 词根拼词 -srcfolder $W/dmg -format UDZO $DMG
echo "$APP"; du -sh $APP $DMG
