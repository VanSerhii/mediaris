# Сборка и устройство

## Пакет

```bash
packaging/build_deb.sh      # пакет окажется в build/
```

## Проверки

```bash
python3 tests/test_core.py        # списки, программа, архив, сканер, спектр
python3 tests/test_player.py      # проигрыватель без окна
python3 tests/test_servers.py     # серверы на местных двойниках
python3 tests/test_archive.py     # архив передач
python3 tests/test_podcasts.py    # подкасты
python3 tests/test_books.py       # аудиокниги, перенос настроек
python3 tests/test_updates.py     # поиск новой версии и проверка пакета
python3 tools/strings.py          # все ли тексты переведены
```

## Приложение для Android

Исходный код в папке `remote/`, готовый файл `mediaris/remote.apk` входит в пакет.

```bash
MEDIARIS_KEY=ключ.jks MEDIARIS_KEY_PASS=пароль tools/build_remote.sh
```

Ключ подписи в хранилище не входит. Для своей сборки создайте собственный: телефон не поставит её поверх приложения с другой подписью.

## Устройство

| Файл | Что делает |
| --- | --- |
| `engine.py`, `videoview.py` | проигрыватель и кадры libmpv в GTK |
| `iptv.py`, `tv.py`, `archive.py`, `recorder.py` | каналы, программа, архив, запись |
| `analyze.py`, `visuals.py` | спектр и собственные виджеты |
| `saver.py`, `light/` | скринсейвер: окно и движок сцен на GLSL (OpenGL 3.3 / GLES 3) |
| `podcasts.py`, `podpage.py`, `bookpage.py` | подкасты и аудиокниги |
| `phone.py`, `phone.html`, `remote/` | пульт с телефона |
| `window.py`, `home.py`, `pages.py`, `stage.py`, `nowplaying.py` | окно и разделы |
| `worker.py` | тяжёлая работа отдельным процессом |
| `extension/` | виджет GNOME |

Данные: `~/.local/share/mediaris`, настройки: `~/.config/mediaris`, кэш: `~/.cache/mediaris`.

## Выпуск новой версии

1. Поменяйте номер в `mediaris/__init__.py`, `extension/metadata.json` и `data/*.metainfo.xml`, допишите `CHANGELOG.md`.
2. Отправьте метку, например `v1.01`, или создайте выпуск с такой меткой на сайте.

GitHub Actions соберёт пакет, проверит его и опубликует выпуск. Программа у пользователей найдёт его сама. Нумерация: 1.0, 1.01, 1.02. Перед версией пакета стоит `1:`: до первого выпуска были пробные сборки с большими номерами.
