# Cisco 7940/7960 SIP phone server

An all-in-one, single-file Python program that turns a PC into a small home/office phone system for old **Cisco 7940G / 7960G IP phones running the SIP firmware**. No Asterisk, no PBX software: one script with a graphical interface.

> 🇮🇹 Documentazione in italiano: [README.it.md](README.it.md)

It includes:

| Service | What it does |
|---|---|
| **TFTP server** | Serves firmware and per-phone configuration; phones are provisioned automatically |
| **SIP registrar / proxy** | Extensions, calls between phones, call hold, voicemail, RTP relay |
| **SNTP server** | Correct time on the phone display |
| **HTTP server** | XML services (directory, weather, news), idle image, home-screen logo |
| **Tk GUI** | Manage phones, ringtones, logo, intercom, alarms, trunk, log |

## Features

- Automatic extension assignment to new phones (or manual, by MAC)
- Calls between extensions, hold with music on hold, RTP relay (also for Tailscale clients)
- **Voicemail** (Messages key and message-waiting lamp)
- **Information lines** read by a synthetic voice: directory, news (RSS), weather, time/date, music
- **Alarm / wake-up calls** and "call everyone" announcements with text-to-speech (Windows voice or [Piper](https://github.com/rhasspy/piper))
- **Intercom** (`7` + extension): the dialed phone answers on speaker, using a dedicated *line 2*, so normal calls on line 1 keep ringing
- **Announcement to all phones** (dial `700`): a chime (several to choose from, or your own file) and then your voice on every other phone
- **Outbound SIP trunk** ("External line" tab): register to a SIP provider and dial `9` + number; incoming calls go to a chosen extension or voicemail
- **Softphone** inside the program (like MicroSIP): use the PC with a headset as extension `110`
- Custom **ringtones**, **wallpapers**, **idle image** and **home-screen logo** (replaces the Cisco logo)
- Remote phone reboot (SIP check-sync), diagnostic log, crash log
- Several houses linked together over Tailscale ("Other house" tab)

> **Note:** the program's interface is in Italian. Tab names: *Telefoni* = Phones, *Suonerie* = Ringtones, *Firmware*, *Servizi* = Services, *Logo*, *Interfono* = Intercom, *Telefono* = Softphone, *Chiama* = Call / announcements, *Messaggi* = Voicemail, *Linea esterna* = External line (SIP trunk), *Sveglie* = Alarms, *Altra casa* = Other house, *Collegamento* = Help, *Log*. Button *Avvia server* = Start server, *Riavvia tutti* = Reboot all.

## Requirements

- Python 3.9+ with Tk (included in the Windows installer from python.org; on Debian/Ubuntu: `sudo apt install python3-tk`)
- Optional: `pip install -r requirements.txt` (Pillow, numpy, sounddevice, piper-tts)
- Cisco 7940G or 7960G phone(s) and a **SIP firmware image** (for example `P0S3-8-12-00`). The firmware is Cisco's property and **is not included** in this repository
- Phones and PC on the same LAN
- Administrator rights (Windows) or `sudo` (Linux): TFTP uses UDP port 69 and SNTP uses UDP port 123

## Quick start

1. Download `cisco_voip_gui.py` (and optionally `requirements.txt`).
2. Create a folder `tftp` next to the script and copy your SIP firmware files into it (or use the **Firmware** tab).
3. Run it as administrator:
   - Windows (PowerShell as Administrator): `python cisco_voip_gui.py`
   - Linux: `sudo python3 cisco_voip_gui.py`
4. Check the server IP shown at the top, then press **Start server**.
5. Point the phone to the PC: on the phone, *Settings → Network Configuration → TFTP Server* (or DHCP option 66) = the PC's IP, then reboot the phone.
6. The phone appears in the **Phones** tab with an automatic extension (101, 102…). Rename it with *Modify*.
7. Allow Python through the firewall when Windows asks (UDP 69, 123, 5060, TCP 8080).

Command line / background mode: `python cisco_voip_gui.py --help` (for example `--headless`).

### Windows executable

Run `build_exe.bat` next to the script: it installs PyInstaller, builds `CiscoVoIP.exe` and creates a Desktop shortcut.

## Dialing plan (defaults, all configurable)

| Number | Action |
|---|---|
| `101`, `102`… | phone extensions |
| `7` + extension, e.g. `7102` | intercom (auto-answer on line 2 of the phone) |
| `700` | announcement to all phones, with chime |
| `0` | reads the list of extensions |
| `90` | voicemail (Messages key) |
| `81` / `82` / `83` / `84` | news / weather / time / music |
| `9` + number | outside call through the SIP trunk |
| `110` | the softphone on the PC |

### Intercom setup (line 2)

The 7940 has one auto-answer setting **per line**, not per call. That is why the intercom uses its own line:

1. The program registers *line 2* of every phone as `7`+extension (e.g. `7102`, named "Intercom"). In the **Phones** tab choose *Line 2 = Intercom*.
2. Reboot the phones (button **Reboot all**) so they read the new configuration.
3. On each phone: *Settings → Call Preferences → Auto Answer*: **Off for line 1, On for line 2**.
4. If the phone answers but you hear nothing from the speaker, switch the **Headset** key off and hang up the handset.

## Security notes

This is meant for a trusted home/office LAN, **not for the Internet**:

- The SIP server accepts registrations without authentication.
- The SIP trunk password is stored in clear text in `config.json`.
- Phone passwords and configuration files are served over plain TFTP.

Do not expose ports 69, 123, 5060 or 8080 to the Internet. Never commit `config.json` (it is in `.gitignore`).

## Status and known limits

- Developed and tested with Cisco 7940G, SIP firmware 8.12.
- The 7960 should behave the same, but is untested.
- The outbound trunk was tested against a simulated provider, not a real one.
- The softphone needs `sounddevice` and works best with a headset (no echo cancellation).
- The 7940 cannot display pushed text messages; there is no phone-to-phone text messaging.
- The name of the per-line auto-answer key in the configuration file is not documented; if the program's setting does not take effect, set Auto Answer from the phone menu.
- Changing the home-screen logo needs a phone reboot, because the phone reads it only at start-up.

## Troubleshooting

- Open the **Log** tab and look for the lines about your phone: `REGISTRATO` (registered), `RIFIUTATA` (rejected, with the SIP code) and `RIAVVIO` (reboot).
- If the program closes by itself, `crash.log` next to the script contains the reason.
- Phone does not download the firmware: try *Classic 7940 mode* in the **Phones** tab, then reboot.

## Disclaimer

This project is not affiliated with, endorsed by or supported by Cisco Systems. "Cisco" is a trademark of Cisco Systems, Inc. Firmware images are not distributed here. Use at your own risk.

## License

[MIT](LICENSE)
