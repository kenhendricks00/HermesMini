<div align="center">

# Hermes Mini

**A face for your voice assistant. A tiny dashboard when you need it.**

<img src="fluid.gif" width="240" alt="Cyan eyes blinking and glancing around"> <img src="expressions.gif" width="240" alt="Listening, thinking, speaking and sleeping animation previews">

Windows 11 · Divoom MiniToo · Python 3.13 · 160 × 128

</div>

Hermes Mini gives the MiniToo a simple job: show the one thing worth looking at right now. Ask about the weather, check a score or start a tea timer. The card takes over the screen, then the eyes come back.

[Hermes Desktop](https://github.com/NousResearch/hermes-agent) handles wake detection, conversation and tools. This project handles the display. **You can use the cards without a voice account or API key.**

## First run

1. Pair the MiniToo in Windows Bluetooth settings. Close other Divoom display clients. Bluetooth RFCOMM drives the screen even when USB audio is connected.
2. Install Python 3.13 for Windows and Git. Run these commands in PowerShell:

```powershell
cd $HOME
git clone https://github.com/kenhendricks00/HermesMini.git
cd HermesMini
py -3.13 -m pip install -r requirements.txt
Get-PnpDevice -Class Bluetooth | Where-Object InstanceId -like 'BTHENUM\DEV_*' | Select-Object FriendlyName,InstanceId
```

3. Find your MiniToo's Bluetooth serial device. Copy the 12 hex digits after `DEV_` for your device, not the audio endpoint. Save them as six colon-separated pairs in `device.txt` next to `panel.py`. Do not commit this file.

```powershell
$mac = Read-Host 'MiniToo address (six hex pairs separated by colons)'
if ($mac -notmatch '^([0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}$') { throw 'Check the address' }
Set-Content device.txt $mac -Encoding ascii
py -3.13 panel.py
```

Leave that terminal open. In another PowerShell window, run `cd $HOME\HermesMini` and try a card:

| Display | Command | What to expect |
|---|---|---|
| PC usage | `py -3.13 minigui.py system` | CPU, GPU and memory snapshot. GPU needs NVIDIA's `nvidia-smi`. |
| Countdown | `py -3.13 minigui.py timer 120 Tea` | A visual timer in seconds. `py -3.13 minigui.py cancel` clears it. |
| Reminder | `py -3.13 minigui.py reminder "3 PM" "Call home" "Today"` | Displays now, does not schedule an alarm. |
| Music | `py -3.13 minigui.py music` | Windows media session snapshot. Artwork depends on the player. |
| Sports | `py -3.13 minigui.py score Eagles` | ESPN scoreboard snapshot. Requires internet. |
| Custom | `py -3.13 panel.py "Build" "Done" "Tests passed" "Local"` | Four short strings: heading, value, detail and footer. |

**Cards last 18 seconds.** The latest one wins. A single running countdown continues underneath and takes priority at zero. Starting a new timer replaces the previous one. This is not a reliable alarm: Bluetooth uploads can skip seconds or show the device loading screen.

### Weather and voice

For automatic weather cards, use the [weather-card script](https://github.com/kenhendricks00/hermes-weather-cards). In a local copy of `weather_card.py`, insert the contents of `weather_hook.txt` once, immediately before the successful `status = 0` in `main`. A fresh forecast sends current conditions in Fahrenheit to `$HOME\HermesMini`. Offline replays do not. Forecasts by [Open-Meteo](https://open-meteo.com/).

For delegated voice requests, copy `minitoo-cards` into the active Hermes profile's `skills` folder and start a new chat. Enable local wake detection in Desktop and choose the MiniToo USB mic. Only requests that actually run a card tool can update the screen. No transcripts are scraped. Listening and speaking expressions are inferred from Windows audio sessions, not official assistant events. The GIFs above show the available artwork, not a recording of a live conversation.

**Optional audio routing:** On Windows 11 with the packaged `NousResearch.HermesBundled` app, connect USB audio and open Desktop voice so the audio service exists. Inspect `route.ps1` before running it. `./route.ps1 -DryRun` previews the endpoints, `./route.ps1 -Apply` changes only the app's persisted microphone and speaker choices, and `./route.ps1 -Rollback` restores the local snapshot. This uses a Windows interface that may change. Skip it for other builds.

## Stop, recover, and protect your data

- Stop with Ctrl+C or `New-Item panel.stop -ItemType File`. Remove `panel.stop` before restarting. Only one display writer should run.
- No display? Confirm the serial address, keep the speaker nearby, close other controllers and power-cycle the MiniToo. The controller retries with backoff.
- `panel.json`, `deadline.json`, `playing.jpg` and `device.txt` are local and may contain private information. Stop the controller before clearing them. Never show secrets on a shared screen.
- The display code does not record audio. Desktop voice and third-party sources have their own data policies.

## Credits

Independent community project, not affiliated with Divoom or Nous Research. Inspired by [Hermes GenUI](https://github.com/sagarmainkar/hermes-genui). Mini cards are Python-rendered images, not interactive GenUI blocks. Protocol references: [divoom-minitoo](https://github.com/bugzmanov/divoom-minitoo) and [divoom-minitoo-dotnet](https://github.com/sirnugget11/divoom-minitoo-dotnet). Windows routing reference: [EarTrumpet](https://github.com/File-New-Project/EarTrumpet).
## Extra glance blocks

Run `py -3.13 blocks.py` followed by one of these argument lists. Quote each text field. Examples describe inputs, not connected services.

```
progress "Download" 62 "Complete"
next "2030-03-02T15:00" "Meeting"
chart "CPU" "12,32,30,52" "%"
delivery "Parcel" 3 "Expected today"
home "Desk lamp" "On" "Brightness 60%"
checklist 1 "Keys" "Wallet" "Phone"
tick
today "Weather|Clear|This morning" "Calendar|2 PM|Meeting"
agent working "Building" "Running tests"
```

Use a future ISO timestamp (local if no offset). Up next shows for up to two minutes. Charts take 2 to 120 values in time order. Delivery stages 1 to 4 mean ordered, shipped, out for delivery, delivered. Checklist stores a completed prefix count in check.json. Tick advances one item. Today rotates 1 to 6 pages every six seconds; each has three pipe-separated fields. Agent states: working, waiting, done, error. Use real, non-sensitive values from your tools. These are push displays, not continuous background monitors or home controls. Run `py -3.13 -m unittest test_blocks` for offline checks.
## Optional instant switching

**This permanently replaces all three custom faces on the paired MiniToo.** Save anything you want to keep in the vendor app first. Stop `panel.py`, confirm `device.txt` points to your own device, then run:

```powershell
py -3.13 stored.py --replace-all-three
py -3.13 panel.py
```

Only run the first command during setup or to update artwork. Leave Bluetooth connected until the three save acknowledgments arrive. A failed upload can leave a partially replaced slot. The local `stored.enabled` flag tells the controller to select idle, listening and speaking by ID instead of sending the animations again. Cards still stream live. Remove the flag and restart the controller to use live uploads again (that does not restore old faces). Remove the flag before switching hardware. Protocol details: [MiniToo custom faces](https://github.com/bugzmanov/divoom-minitoo/blob/main/FINDINGS.md).
## Sleep mode

After ten minutes without a card, visual timer or detected Desktop voice session, the eyes close and breathe under floating Zs. The dim loop uploads once and plays on the device. A new card or Desktop voice activity wakes the display. The panel does not listen for a wake phrase itself. The sleep upload may briefly delay a wake during transfer. Stored faces remain intact.

Optional: create an empty `peek.enabled` file beside `panel.py` and restart the panel to react to a sudden loud peak with one open eye. This reads the Windows Divoom capture level meter while asleep, not audio samples. It does not trigger voice and may require an already active capture endpoint. Delete the file and restart to disable. Off by default.

## Morning cards, alarms and voice

- The first voice session between 5 am and noon local time requests Today in the background. Use `python morning.py --show` for a manual check. Set `MINI_LAT` and `MINI_LON` to approximate local coordinates before starting the panel to enable weather (sent to Open-Meteo). Calendar uses your signed-in Hermes CLI with Google Calendar connected. Only the next event time is displayed. Missing sources are skipped.
- `python minigui.py timer 10 Test` starts a countdown. At zero the face pulses and the chime repeats about every three seconds, rising to a capped level. Use `python minigui.py dismiss` to stop it. Cutoff is one minute after expiry. Sound requires the exact Divoom USB output on Windows and pauses during detected speech. No fallback to default speakers. Keep the panel running.
- Wake uses the stored listening face directly. `python restart_panel.py` reloads the panel on Windows.

### Optional MiniToo Echo Guard

Copy `desktop-plugins/mini-echo-guard` into your Hermes home under `desktop-plugins` and start a fresh GPT Live call. This local plugin wraps the renderer microphone request, skipping only the optional raw interruption tap when the primary Divoom Audio track already has echo cancellation. It does not record audio. Server-side interruptions remain available, but local interruption timing may change. Tested on Windows Desktop 2026.8587.2368.0; other renderer hashes or call positions bypass the workaround. Remove the plugin folder and relaunch Desktop to undo.
