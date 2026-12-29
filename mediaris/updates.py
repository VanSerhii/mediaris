"""Новые версии из выпусков программы на GitHub. Без GTK.

Спрашивает только GitHub и ничего о человеке не сообщает. Пакет принимается лишь с контрольной суммой SHA-256, которую у файла указал сам
GitHub; установщик с правами администратора сверяет её ещё раз на своей копии, так что подменить файл по дороге нельзя."""
import hashlib
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass

from . import REPO, VERSION

PACKAGE = "mediaris"
API = REPO.replace("https://github.com/", "https://api.github.com/repos/") + "/releases?per_page=20"
HOSTS = {"github.com", "api.github.com", "objects.githubusercontent.com", "release-assets.githubusercontent.com"}
HELPER = "/usr/libexec/mediaris-update"
LARGEST = 80 << 20


@dataclass
class Release:
    version: str
    notes: str = ""
    page: str = ""
    url: str = ""
    sha256: str = ""
    size: int = 0


def order(text):
    """«v1.10.2» -> (1, 10, 2); пробные и непонятные версии - None."""
    found = re.fullmatch(r"v?(\d+)\.(\d+)(?:\.(\d+))?", text or "")
    return tuple(int(x or 0) for x in found.groups()) if found else None


def safe(url):
    parts = urllib.parse.urlsplit(url)
    return parts.scheme == "https" and parts.hostname in HOSTS


def plain(text, limit=1800):
    """Описание выпуска без разметки; если есть раздел «Что нового», только он."""
    text = (text or "").replace("\r", "")
    part = re.search(r"(?ims)^#+[^\n]*(?:что нового|what.?s new)[^\n]*\n(.*?)(?=^#+ |\Z)", text)
    text = part[1] if part else text
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)|```.*?```", "", text, flags=re.S)
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"(?m)^\s*#+\s*|\*\*|`", "", text)
    text = re.sub(r"(?m)^\s*[-*]\s+", "• ", text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return text if len(text) <= limit else text[:limit].rsplit("\n", 1)[0] + "\n…"


def newest(releases, current=VERSION):
    best, best_key = None, order(current)
    for data in releases if isinstance(releases, list) else []:
        key = order(str(data.get("tag_name") or ""))
        if key is None or data.get("draft") or data.get("prerelease") or key <= best_key:
            continue
        release = Release(data["tag_name"].lstrip("v"), plain(data.get("body")), str(data.get("html_url") or ""))
        for asset in data.get("assets") or []:
            name, url, digest = str(asset.get("name")), str(asset.get("browser_download_url")), str(asset.get("digest") or "").lower()
            if re.fullmatch(PACKAGE + r"_[\w.~+-]+_all\.deb", name) and safe(url) and re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
                release.url, release.sha256, release.size = url, digest[7:], int(asset.get("size") or 0)
        best, best_key = release, key
    return best


class _Redirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, stream, code, message, headers, url):
        if not safe(url):
            raise urllib.error.URLError("unexpected address")
        return super().redirect_request(request, stream, code, message, headers, url)


def _open(url):
    request = urllib.request.Request(url, headers={"User-Agent": f"{PACKAGE}/{VERSION}"})
    return urllib.request.build_opener(_Redirects).open(request, timeout=20)


def check(opener=_open):
    """Release новее нашей, None - новее нет. LookupError - выпусков на GitHub ещё не было."""
    try:
        with opener(API) as stream:
            data = json.loads(stream.read(LARGEST))
    except urllib.error.HTTPError as error:
        if error.code == 404:
            raise LookupError from error
        raise
    if not data:
        raise LookupError
    return newest(data)


def download(release, folder, progress, opener=_open):
    os.makedirs(folder, mode=0o700, exist_ok=True)
    path = os.path.join(folder, f"{PACKAGE}.deb")
    digest, done = hashlib.sha256(), 0
    with opener(release.url) as stream, open(path, "wb") as file:
        while part := stream.read(65536):
            done += len(part)
            if done > LARGEST:
                raise ValueError("too large")
            digest.update(part)
            file.write(part)
            progress(done / release.size if release.size else 0)
    if digest.hexdigest() != release.sha256:
        os.unlink(path)
        raise ValueError("checksum")
    return path
