#!/bin/bash
# Собирает build/mediaris_ВЕРСИЯ_all.deb. Нужен только dpkg-deb.
# «1:» перед версией: нумерация начата заново, и для Ubuntu 1.0 должна быть новее прежней 3.4.2. В имя файла и в программу оно не попадает.
set -e
cd "$(dirname "$0")/.."
V=$(python3 -c 'import re;print(re.search(r"VERSION = \"(.+?)\"",open("mediaris/__init__.py").read())[1])')
R=build/root; rm -rf build; mkdir -p $R/{DEBIAN,usr/bin,usr/libexec,usr/share/polkit-1/actions,usr/lib/systemd/user,usr/share/{mediaris,applications,metainfo,icons,doc/mediaris,gnome-shell/extensions/mediaris@VanSerhii}}
cp -r mediaris $R/usr/share/mediaris/; find $R -name __pycache__ -prune -exec rm -rf {} +
cp -r data/icons/hicolor $R/usr/share/icons/
cp data/*.desktop $R/usr/share/applications/; cp data/*.metainfo.xml $R/usr/share/metainfo/
cp data/mediaris-update $R/usr/libexec/; cp data/polkit/*.policy $R/usr/share/polkit-1/actions/
cp CHANGELOG.md $R/usr/share/mediaris/; cp ADDITIONAL-TERMS.txt $R/usr/share/doc/mediaris/
cp data/systemd/*.service $R/usr/lib/systemd/user/
cp -r extension/* $R/usr/share/gnome-shell/extensions/mediaris@VanSerhii/
cat > $R/usr/bin/mediaris <<'X'
#!/bin/sh
export PYTHONPATH="/usr/share/mediaris${PYTHONPATH:+:$PYTHONPATH}"
exec python3 -m mediaris "$@"
X
cat > $R/usr/share/doc/mediaris/copyright <<X
Format: https://www.debian.org/doc/packaging-manuals/copyright-format/1.0/
Upstream-Name: Mediaris
Source: https://github.com/VanSerhii/mediaris

Files: *
Copyright: 2026 VanSerhii
License: GPL-3

License: GPL-3
 This program is free software: you can redistribute it and/or modify it under the terms
 of the GNU General Public License version 3. The full text of the license is in
 /usr/share/common-licenses/GPL-3. Additional terms under section 7 are in
 /usr/share/doc/mediaris/ADDITIONAL-TERMS.txt.

X
cat > $R/DEBIAN/control <<X
Package: mediaris
Version: 1:$V
Section: video
Priority: optional
Architecture: all
Installed-Size: $(du -sk $R/usr | cut -f1)
Maintainer: VanSerhii <VanSerhii@users.noreply.github.com>
Homepage: https://github.com/VanSerhii/mediaris
Depends: python3 (>= 3.12), python3-gi, python3-gi-cairo, gir1.2-gtk-4.0 (>= 4.18), gir1.2-adw-1 (>= 1.7), libegl1, python3-mpv, libmpv2, python3-mutagen, python3-numpy, python3-pil, python3-qrcode, ffmpeg, pkexec, espeak-ng-data
Recommends: pipewire-bin, gir1.2-webkit-6.0, gir1.2-manette-0.2, gir1.2-secret-1, gvfs-backends, gvfs-fuse
Suggests: gnome-shell (>= 48), yt-dlp
Description: media center with music, video, IPTV and radio
 A GTK 4 and libadwaita app with a music library and a live spectrum, films
 and series, IPTV with a programme guide, archive, mosaic and recording,
 internet radio, home servers (Plex, Jellyfin, Emby, Lampac, Subsonic, DLNA,
 network folders) and a GNOME Shell widget.
X
cat > $R/DEBIAN/postinst <<'X'
#!/bin/sh
set -e
if [ "$1" = configure ]; then python3 -m compileall -q /usr/share/mediaris/mediaris || true; fi
X
cat > $R/DEBIAN/prerm <<'X'
#!/bin/sh
set -e
find /usr/share/mediaris -name __pycache__ -prune -exec rm -rf {} + 2>/dev/null || true
X
find $R -type d -exec chmod 755 {} +; find $R -type f -exec chmod 644 {} +; chmod 755 $R/usr/bin/mediaris $R/usr/libexec/mediaris-update $R/DEBIAN/{postinst,prerm}
dpkg-deb --root-owner-group -Zxz -b $R build/mediaris_${V}_all.deb; rm -rf $R
