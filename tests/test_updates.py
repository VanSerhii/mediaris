"""Проверка обновлений без сети: python3 tests/test_updates.py"""
import hashlib, io, json, os, sys, tempfile, urllib.error
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from mediaris import updates as U
bad = []
def ok(name, good, info=""): print("✓" if good else "✗", name, "" if good else info); good or bad.append(name)
body = b"deb" * 90000; sha = hashlib.sha256(body).hexdigest(); link = "https://github.com/VanSerhii/mediaris/releases/download/v9.1.0/mediaris_9.1.0_all.deb"
def rel(tag, **k): return {"tag_name": tag, "body": "# Mediaris\nтекст\n## Что нового\n- **Раз** [два](http://x)\n## Установка\n```\nsudo\n```", "html_url": "https://github.com/x", "assets": [{"name": f"mediaris_{tag[1:]}_all.deb", "browser_download_url": link, "digest": "sha256:" + sha, "size": len(body), **k.pop("asset", {})}], **k}
r = U.newest([rel("v1.4.0"), rel("v9.1.0"), rel("v9.0.9"), rel("v10.0.0-beta1"), rel("v11.0.0", prerelease=True), rel("v12.0.0", draft=True)], "1.5.0")
ok("самая новая из обычных", r and r.version == "9.1.0" and r.url == link and r.sha256 == sha, r); ok("описание без разметки", r.notes == "• Раз два", r.notes)
ok("1.10 новее 1.9", U.newest([rel("v1.10.0")], "1.9.9").version == "1.10.0"); ok("новее нет", U.newest([rel("v1.5.0")], "1.5.0") is None)
ok("без суммы не ставим", U.newest([rel("v9.1.0", asset={"digest": None})]).url == ""); ok("чужой адрес не берём", U.newest([rel("v9.1.0", asset={"browser_download_url": "https://evil.example/mediaris_9.1.0_all.deb"})]).url == ""); ok("чужое имя не берём", U.newest([rel("v9.1.0", asset={"name": "other_9.1.0_all.deb"})]).url == "")
with tempfile.TemporaryDirectory() as d:
    seen = []; path = U.download(r, d, seen.append, lambda _u: io.BytesIO(body)); ok("скачано и сверено", open(path, "rb").read() == body and seen[-1] == 1.0)
    try: U.download(r, d, seen.append, lambda _u: io.BytesIO(body + b"x")); ok("подмена замечена", False)
    except ValueError as e: ok("подмена замечена", str(e) == "checksum" and not os.path.exists(path))
def none(_u): raise urllib.error.HTTPError("u", 404, "", {}, None)
try: U.check(none); ok("выпусков ещё нет", False)
except LookupError: ok("выпусков ещё нет", True)
ok("ответ GitHub", U.check(lambda _u: io.BytesIO(json.dumps([rel("v9.1.0")]).encode())).version == "9.1.0")
print("ИТОГ: ошибок", len(bad), bad); sys.exit(bool(bad))
