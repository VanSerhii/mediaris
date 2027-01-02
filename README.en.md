<div align="center">

<img src="docs/images/hero-en.webp" alt="Mediaris: home page, music player and phone remote" width="100%">

A player for music, video, TV, radio, podcasts and audiobooks on Ubuntu. GTK 4, libadwaita, mpv.

[![Release](https://img.shields.io/github/v/release/VanSerhii/mediaris?label=release&color=6d5cff)](https://github.com/VanSerhii/mediaris/releases/latest)
[![Build](https://github.com/VanSerhii/mediaris/actions/workflows/build.yml/badge.svg)](https://github.com/VanSerhii/mediaris/actions/workflows/build.yml)
![Ubuntu 26.04+](https://img.shields.io/badge/Ubuntu-26.04%2B-e95420)
![10 languages](https://img.shields.io/badge/languages-10-4a86cf)
[![GPL-3.0](https://img.shields.io/badge/license-GPL--3.0-5e5c64)](LICENSE)

**[Download](https://github.com/VanSerhii/mediaris/releases/latest)** · [Installation](#installation) · [YouTube](https://www.youtube.com/@VanSerhii) · [Русский](README.md)

<a href="https://youtu.be/rSj9frC_b9Q"><img src="docs/images/youtube-ru.webp" alt="Video: Mediaris in 2 minutes, in Russian" width="560"></a>

The video is in Russian.

</div>

Mediaris opens files from your disk, IPTV channel lists, internet radio, podcasts and the libraries of your home servers. It comes with no channels, films or playlists of its own: it shows what you connect.

## Contents

[Installation](#installation) · [Music](#music) · [Video](#video) · [TV](#tv) · [Radio and sound](#radio-and-sound) · [Podcasts and audiobooks](#podcasts-and-audiobooks) · [Home servers](#home-servers) · [Phone remote](#phone-remote) · [From the couch](#from-the-couch) · [Voice](#voice-control) · [Widget](#gnome-widget) · [Appearance](#appearance) · [Privacy](#privacy) · [Responsibility](#responsibility) · [License](#license)

## Installation

Ubuntu 26.04 or newer is required. Download the `.deb` file from the [release page](https://github.com/VanSerhii/mediaris/releases/latest) and run this in its folder:

```bash
sudo apt install ./mediaris_*_all.deb
```

- **The widget** is turned on in Settings, “System”, and appears after you log out and back in.
- **Updates** are found on this page by the app and installed after you confirm. The package checksum is verified.
- **Removal:** `sudo apt remove mediaris`. Settings stay in `~/.config/mediaris`, data in `~/.local/share/mediaris`.

## Music

![Albums and the player with lyrics](docs/images/music-en.webp)

- Albums, artists, genres, playlists and mixes that update themselves.
- Timed lyrics from an `.lrc` file, from tags or from lrclib.net.
- Waveform and spectrum of every song, three visualisations.
- Gapless playback, crossfade, ReplayGain.
- Tag and cover editing.

### Screensaver

![Nine screensaver pictures](docs/images/saver-en.webp)

Nine full-screen pictures moved by the music itself. They are drawn by the graphics card and take their colours from the song cover. Open it with the button in the player or the V key. Which pictures to show and how often to change them is chosen in the settings.

## Video

![Video library and player](docs/images/video-en.webp)

- Films and series are recognised by file name; the next episode starts by itself.
- Playback resumes where you stopped.
- Tracks, subtitles, speed, A–B repeat, frame capture.
- Subtitle search on OpenSubtitles.com, intro skipping with the open TheIntroDB database.
- Mini window: the video stays in the corner while you do something else.
- A film can be passed to VLC, mpv or another installed player.

## TV

![Programme guide and a live channel](docs/images/tv-en.webp)

- M3U lists and Xtream Codes login, XMLTV guide.
- Programme archive with seeking, live pause, watching from the start.
- Recording with one button or on a schedule. Scheduled recording works with the window closed.
- Programme reminders.

![Channel list and four channels on one screen](docs/images/channels-en.webp)

Up to four channels at once, with sound from the selected one.

## Radio and sound

![Radio stations and the equalizer](docs/images/radio-en.webp)

- The [Radio Browser](https://www.radio-browser.info) catalogue and your own stations by stream address.
- Recording a whole song: its start and end are found from the titles the station sends.
- 10-band equalizer, clear voice, night mode, even channel volume, sleep timer.
- Output choice: HDMI, optical, USB, Bluetooth, AirPlay. Dolby and DTS go to the receiver without re-encoding.

## Podcasts and audiobooks

![Podcasts and audiobooks](docs/images/talk-en.webp)

- Podcast search and catalogue, feeds by address, OPML import and export.
- Chapters, transcripts, bookmarks, downloads, a separate speed for each podcast.
- Subscriptions and positions sync through gpodder and Nextcloud.
- Audiobooks from folders and M4B files: chapters, bookmarks, time left.

## Home servers

| Connection | Sign-in |
| --- | --- |
| Plex | on the Plex website; the app does not receive the password |
| Jellyfin | with a code |
| Emby, Navidrome | name and password |
| DLNA | found in the network automatically |
| Shared folders | SMB, NFS, SFTP, FTP, WebDAV |

The playback position is shared with the server. Search (`Ctrl+K`) covers the disk, servers, music, radio and TV at once.

## Phone remote

![Connecting a phone: search, number check, remote](docs/images/remote-en.webp)

Press the phone icon at the bottom of the sidebar and point the camera at the code.

- **Android:** the app is downloaded straight from your computer or from the [release page](https://github.com/VanSerhii/mediaris/releases/latest) (`mediaris-remote.apk`). It finds the computer in the home network, even after its address changes.
- **iPhone and iPad:** open the page in Safari and add it to the Home Screen.
- **Without installing:** the remote opens in a browser.

A new phone connects only after it is allowed on the computer. While the remote is off, the network port is closed.

## From the couch

![Large view for a TV and the remote](docs/images/couch-en.webp)

`F10` turns on a large full-screen view. The app can be controlled with arrow keys, a remote, a gamepad or a phone.

## Voice control

Commands in your own words, such as “play Polaris One”. Speech is recognised on the computer and is not sent anywhere. The recognition models and the voice are downloaded separately, after your consent.

## GNOME widget

![Widget in the top bar](docs/images/widget-en.webp)

Control music, video and TV from the top bar; see the queue, favourite channels and stations. Position and opacity are adjustable.

## Appearance

![Dark and light themes](docs/images/themes-en.webp)

- Dark and light themes, switching by time of day, several palettes.
- Sections and home page blocks can be hidden and reordered.
- The size adapts to the window and the screen, from a laptop to 4K.
- Kids mode with a PIN.
- Languages: Russian, Ukrainian, English, German, Spanish, French, Italian, Polish, Portuguese, Turkish.

![Built-in help and the “Code and licences” page](docs/images/help-en.webp)

The app has searchable help in all these languages.

## Privacy

There is no telemetry. History and statistics stay on the computer. Third-party services are contacted when you use a feature:

| Service | Purpose |
| --- | --- |
| GitHub | checking for a new version |
| Radio Browser | radio station catalogue |
| iptv-org | channel logos |
| LRCLIB | lyrics |
| TMDB | film descriptions |
| OpenSubtitles.com | subtitles |
| TheIntroDB | intro marks |
| Apple Podcasts | podcast search |

The project is not affiliated with these services.

## Responsibility

Mediaris is only a player. You find and connect playlists, servers and sources yourself, and you are responsible for having the right to watch and record them.

## Reporting a problem

App menu → “Report a problem”: the report is prepared for you and can be read before sending. Or open an [issue](https://github.com/VanSerhii/mediaris/issues).

If you find the program useful, star the repository or [tell me what is missing](https://github.com/VanSerhii/mediaris/issues).

## License

[GPL-3.0](LICENSE), by [VanSerhii](https://github.com/VanSerhii), [YouTube channel](https://www.youtube.com/@VanSerhii). Additional terms on keeping the author's name: [ADDITIONAL-TERMS.txt](ADDITIONAL-TERMS.txt). Modules and their licences are listed in the app: Settings → “Code and licences”.

Building and internals (in Russian): [DEVELOPING.md](DEVELOPING.md).

<sub>The films, albums, channels and stations in the screenshots are fictional.</sub>
