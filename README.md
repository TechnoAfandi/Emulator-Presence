<div align="center">

<img src="docs/logo.png" width="110" alt="Emulator Presence logo">

# Emulator Presence

**اعرض اللعبة التي تلعبها على المحاكي في حالة ديسكورد تلقائيًا**<br>
**Show the game you're playing on an emulator in your Discord status, automatically**

[![Release](https://img.shields.io/github/v/release/TechnoAfandi/Emulator-Presence?style=for-the-badge&color=5865f2)](https://github.com/TechnoAfandi/Emulator-Presence/releases/latest)
[![Downloads](https://img.shields.io/github/downloads/TechnoAfandi/Emulator-Presence/total?style=for-the-badge&color=8b5cf6)](https://github.com/TechnoAfandi/Emulator-Presence/releases)
[![Platform](https://img.shields.io/badge/Windows-10%20%7C%2011-0ea5e9?style=for-the-badge&logo=windows)](#)
[![License](https://img.shields.io/github/license/TechnoAfandi/Emulator-Presence?style=for-the-badge&color=22c55e)](LICENSE)

[**⬇️ تحميل / Download**](https://github.com/TechnoAfandi/Emulator-Presence/releases/latest) · [العربية](#العربية) · [English](#english)

<img src="docs/screenshot.png" alt="Emulator Presence" width="860">

</div>

---

<div dir="rtl">

## العربية

**Emulator Presence** برنامج صغير يتعرف على المحاكي المفتوح عندك، ويقرأ اسم اللعبة من نافذته، ويعرضه في حالة ديسكورد (Rich Presence) مع غلاف اللعبة والوقت. لما تقفل المحاكي، الحالة تختفي تلقائيًا.

### ✨ المميزات

- **🎮 يتعرف على المحاكيات** من اسم ملف التشغيل، وتقدر تضيف أي محاكي أو برنامج.
- **🏷️ يقرأ اسم اللعبة** من عنوان النافذة، ويتجاهل أرقام الإصدارات والـ FPS.
- **🖼️ غلاف اللعبة تلقائيًا** من ويكيبيديا، بدون مفتاح API.
- **🔀 يتبع المحاكي المفتوح قدامك** لو عندك أكثر من محاكي.
- **🔌 يرجع يتصل لوحده** لو أعدت تشغيل ديسكورد.
- **🛡️ لا يحتاج توكن** ولا تسجيل دخول؛ يكفي Application ID، وهو رقم عام.

### 📥 التحميل والتشغيل

1. حمّل **`EmulatorPresence-x.x.x.exe`** من صفحة [**الإصدارات (Releases)**](https://github.com/TechnoAfandi/Emulator-Presence/releases/latest) وشغّله.
2. من [Discord Developer Portal](https://discord.com/developers/applications) أنشئ تطبيقًا وانسخ **Application ID**.
3. في البرنامج افتح **Settings & connection**، والصق الرقم، واضغط **Save & connect**.
4. خلّي برنامج ديسكورد مفتوحًا، وشغّل المحاكي.

> [!NOTE]
> البرنامج غير موقّع رقميًا، فممكن تظهر لك رسالة Windows SmartScreen. اضغط **More info** ثم **Run anyway**.

</div>

---

## English

A small Windows desktop companion that detects your emulators and updates your Discord Rich Presence automatically.

It reads executable names and window titles, shows the current game and elapsed time, finds matching game covers automatically, follows the focused emulator, and clears its own presence when the emulator closes. It reconnects when Discord restarts. Settings, artwork caches, and logs stay on your computer.

## Start

Download **`EmulatorPresence-x.x.x.exe`** from the [**Releases**](https://github.com/TechnoAfandi/Emulator-Presence/releases/latest) page and run it. You don't need Python.

1. Open **Settings & connection**.
2. Visit [Discord Developer Portal](https://discord.com/developers/applications). Select your existing bot application, or create an application.
3. Under **General Information**, copy **Application ID**. Paste it into **Shared Application ID** and select **Save & connect**.
4. Keep the Discord **desktop** client running and signed in. Enable activity sharing in Discord if you want others to see the presence.
5. Open your emulator. The app should show **Live on Discord** after Discord acknowledges the update.

The Application ID is public. A bot token, client secret, user token, bot invitation, and running bot server are not required. Your existing bot can continue to operate normally. Discord documents [Rich Presence without authentication](https://docs.discord.com/developers/discord-social-sdk/development-guides/setting-rich-presence#rich-presence-without-authentication) and [where to find the Application ID](https://support-dev.discord.com/hc/en-us/articles/360028717192-Where-can-I-find-my-Application-Team-Server-ID).

## Profiles

The initial profiles are:

| Profile | Executable names |
| --- | --- |
| Kyty | `kyty_emulator.exe`, `kyty.exe` |
| Eglantine / Eden | `eglantine.exe`, `eglantine-qt.exe`, `eden.exe`, `eden-qt.exe`, `edin.exe` |
| Lichii | `lichii.exe`, `lichi.exe`, `litchi.exe` |

Kyty's launcher is deliberately excluded: leaving only the launcher open should not show a game as running. These initial aliases are editable; use **Choose a running app…** to capture the actual executable name for your build. The **Add emulator** button supports other apps, too.

Under **Artwork & advanced options**, **Only these executable paths** limits a profile to particular builds. Separate full paths with semicolons, or leave empty to match any folder. A matching path-specific profile takes priority over a generic profile with the same executable name. Update these filters if you move a port or emulator to another folder.

### Text and artwork

**Presence name**, **Details**, **State**, and **Image tooltip** support:

| Placeholder | Value |
| --- | --- |
| `{app}` | Profile name, such as `Kyty` |
| `{game}` | Detected game name |
| `{process}` | Executable basename |

Example: presence name `{app}`, details `{game}`, state `Playing on {app}`. Set the presence name to `{game}` if you prefer the game on the top line. Current Discord documentation supports [overriding the displayed application name](https://docs.discord.com/developers/discord-social-sdk/development-guides/setting-rich-presence#setting-the-application-name). The registered application name may appear in other Discord surfaces or older clients.

**Find game artwork automatically** is enabled by default, including for existing profiles. The tool searches Wikipedia using the detected game title, matches it to a game article, and sends the cover image URL to Discord. No API key or image upload is needed. The preview displays the downloaded cover. Only the game title is sent in the search; executable paths and your Discord Application ID are not sent to Wikipedia.

Matching ignores capitalization, punctuation, accents, and video-game disambiguation suffixes, while preserving sequel numbers and title words. Series, characters, and unrelated results are excluded. If no close match exists, or the network is unavailable, the tool keeps showing your game without an automatic cover. Discord may show the application's default image in that case. Ambiguous games with the same name can still need a manual override.

Successful lookups and preview images are cached under `%APPDATA%\Emulator Presence\artwork` for 30 days. Failed matches are retried after a day; network errors after five minutes. Existing cached covers remain usable while offline. **Refresh** beneath the preview retries lookup for the active game. Searches run in a separate background worker and respect the normal 15-second presence update interval; finding a cover does not reset play time.

To override automatic artwork, enter an image under **Artwork & advanced options**. Use an asset key uploaded under your Discord application's **Rich Presence → Art Assets**, or a public image URL. A manual image always takes priority. Turn automatic artwork off per profile if desired. You can optionally supply a different Application ID per profile for separate registered names and artwork libraries.

Cover lookup uses the documented [MediaWiki search API](https://www.mediawiki.org/wiki/API:Search) and [PageImages API](https://www.mediawiki.org/wiki/Extension:PageImages#API). Discord supports [external image URLs for Rich Presence artwork](https://docs.discord.com/developers/discord-social-sdk/development-guides/setting-rich-presence#setting-assets).

An optional title regex must contain a named `game` group. For example, `Playing: (?P<game>.+?) \[` extracts a title from `Playing: Game Name [60 FPS]`.

### Switching and background operation

- The tool scans every two seconds. It publishes only when activity changes, spacing updates at least 15 seconds apart. This is the tool's conservative interval, not a claim about Discord's server limit.
- With **Prefer the focused emulator** enabled, focusing another matching emulator switches presence. Focusing an unrelated app keeps the current emulator active.
- With that option disabled, the first matching profile in the list takes priority.
- Pausing or closing an emulator clears the tool's presence on the next scan. **Quit** also clears it. Discord's built-in activity detection or an emulator's own presence integration can still show their own activities.
- Closing the window keeps it running in the notification tray by default. Double-click the tray icon to reopen it, or use **Quit** to stop.
- **Start with Windows** is opt-in under Settings. It starts minimized and uses only the current user's startup registry entry. Keep the executable in a permanent location before enabling it.
- Launching the tool again opens the existing window instead of starting another monitor.
- **Ctrl+S** saves the current form; **Ctrl+Q** quits.

## Settings and troubleshooting

Settings: `%APPDATA%\Emulator Presence\config.json`  
Log: `%APPDATA%\Emulator Presence\emulator-presence.log`

The settings folder is accessible from **Settings & connection**. Changes save atomically. Invalid existing configuration files are preserved and reported on launch. Logs rotate and include detected game titles and connection errors; they do not contain account tokens.

If the app says **Setup needed**, enter an Application ID. If it says **Discord unavailable**, verify the ID, open Discord desktop under the same Windows account, and wait for an automatic retry. If Discord rejects an image, remove the image key or check that it belongs to the selected Application ID. If the tool shows a live presence but friends cannot see it, check Discord's activity sharing settings. A web browser Discord session alone cannot accept this Windows IPC connection.

## Run from source

Requires Windows and Python 3.11 or newer.

```powershell
python -m pip install -r requirements.txt
python app.py
```

```powershell
# Inspect detection without publishing anything to Discord.
python app.py --diagnose

# Run a console monitor; Ctrl+C clears presence and exits.
python app.py --headless

# Start in the notification tray.
python app.py --minimized

# Run automated tests; tests use a simulated Discord endpoint.
python -m unittest discover -s tests -v

# Package a standalone Windows executable.
.\build.ps1
```

The implementation uses Discord's documented [local IPC transport and SET_ACTIVITY command](https://docs.discord.com/developers/topics/rpc). It does not modify the Discord client, log in as a user, or run a web server.

---

<div align="center">

Made by **[Techno Afandi](https://technoafandi.com/)** · [All projects](https://github.technoafandi.com/) · MIT License

</div>
