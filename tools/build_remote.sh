#!/bin/bash
# Собирает приложение «Пульт» для Android: mediaris/remote.apk
# Нужны пакеты Ubuntu: android-sdk-platform-23 aapt apksigner dalvik-exchange zipalign default-jdk-headless librsvg2-bin
# Подпись: файл ключа в MEDIARIS_KEY, пароль в MEDIARIS_KEY_PASS. Ключ один на все версии, иначе телефон не примет обновление. В исходный код он не входит.
set -e
cd "$(dirname "$0")/.."
: "${MEDIARIS_KEY:?укажите файл ключа}" "${MEDIARIS_KEY_PASS:?укажите пароль ключа}"
export MEDIARIS_KEY_PASS
V=$(python3 -c 'import re;print(re.search(r"VERSION = \"(.+?)\"",open("mediaris/__init__.py").read())[1])')
SDK=$(ls /usr/lib/android-sdk/platforms/*/android.jar | head -1); T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
C=$(python3 -c 'import sys;a,b=(sys.argv[1].split(".")+["0"])[:2];print(int(a)*100+int(b))' "$V")  # 1.0 -> 100, 1.01 -> 101
cp -r remote/res remote/assets "$T"/
I=data/icons/hicolor/scalable/apps/io.github.VanSerhii.Mediaris.svg
for s in hdpi:72 xhdpi:96 xxhdpi:144 xxxhdpi:192; do rsvg-convert -w ${s#*:} -h ${s#*:} $I -o "$T/res/mipmap-${s%:*}/ic.png"; done
rsvg-convert -w 264 -h 264 $I -o "$T/mark.png"; python3 - "$T" <<'P'
import sys
from PIL import Image
t = sys.argv[1]; mark = Image.open(t + "/mark.png").convert("RGBA"); full = Image.new("RGBA", (432, 432)); full.alpha_composite(mark, (84, 84)); full.save(t + "/res/drawable-nodpi/front.png")
P
rsvg-convert -w 256 -h 256 $I -o "$T/assets/icon.png"
python3 - $I <<'P'
import subprocess, sys
from PIL import Image
for size in (180, 512):  # значок для домашнего экрана: на iPhone прозрачных углов не бывает
    k = int(size * .84); subprocess.run(["rsvg-convert", "-w", str(k), "-h", str(k), sys.argv[1], "-o", "/tmp/mark.png"], check=True)
    full = Image.new("RGB", (size, size), "#0d0d14"); m = Image.open("/tmp/mark.png").convert("RGBA"); full.paste(m, ((size - k) // 2,) * 2, m); full.save(f"mediaris/remote-icon-{size}.png")
P
sed "s/android:versionCode=\"[0-9]*\"/android:versionCode=\"$C\"/; s/android:versionName=\"[^\"]*\"/android:versionName=\"$V\"/" remote/AndroidManifest.xml > "$T/AndroidManifest.xml"
mkdir "$T/cls"; find remote/src -name '*.java' > "$T/list"
javac -nowarn -Xlint:-options -source 8 -target 8 -bootclasspath "$SDK" -encoding UTF-8 -d "$T/cls" @"$T/list"
dalvik-exchange --dex --min-sdk-version=24 --output="$T/classes.dex" "$T/cls"
aapt package -f -M "$T/AndroidManifest.xml" -S "$T/res" -A "$T/assets" -I "$SDK" -0 arsc -F "$T/a.apk"
(cd "$T" && aapt add a.apk classes.dex > /dev/null)
zipalign -f -p 4 "$T/a.apk" "$T/b.apk"
apksigner sign --ks "$MEDIARIS_KEY" --ks-pass env:MEDIARIS_KEY_PASS --out mediaris/remote.apk "$T/b.apk"
rm -f mediaris/remote.apk.idsig; apksigner verify --verbose mediaris/remote.apk | head -6; ls -l mediaris/remote.apk
