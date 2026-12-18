# kemper-remote-bridge

Use a hardware **Kemper Profiler Remote** foot controller with the **Profiler
Native** app, without a hardware Profiler in the loop.

The Remote normally talks only to a Profiler head, rack or Stage over Ethernet.
This bridge runs on your computer, answers the Remote as if it were a Profiler,
and turns the Remote's buttons and expression pedal into MIDI control changes
that Profiler Native (standalone or as a plugin in a DAW) responds to.

This is an unofficial hobby project. It is not affiliated with or endorsed by
Kemper GmbH. "Kemper", "Profiler" and related names are trademarks of their
owner. It works for one setup (see *Tested with*) and may not work for yours.

## What works

| Remote control | What the bridge does |
| --- | --- |
| Effect buttons I–IIII | Send CC 75–78, like the hardware. Assign effects to them in Profiler Native. |
| Expression pedal 1 | Volume (CC 7), or wah (CC 1) while the wah switch is on. |
| Button I (configurable) | Wah switch: turns module A on/off explicitly and moves the pedal between volume and wah. |
| Rig buttons 1–5 | Switch modules B, C, D, X and MOD on/off with explicit messages (CC 18–20, 22, 24); the button's LED shows the state. |
| LOOPER | Flips the pedal between volume and wah by hand. |
| TUNER | Shows/hides the tuner (CC 31, latched). |
| TAP | Tap tempo (CC 30, standalone app only). |
| LEDs | Effect buttons, TAP, TUNER and LOOPER LEDs follow what the bridge has sent. |
| Screen | Shows a start-up layout recorded from a rack. It is static. |

## What doesn't

- **Changing rigs.** Profiler Native does not act on the hardware Profiler's
  rig and bank messages (CC 50–54, CC 48/49) and has no documented MIDI message
  for changing rigs, so the rig buttons switch effect modules instead. The bank
  buttons still send CC 48/49 and do nothing in Native.
- **Feedback from the app.** Profiler Native has no MIDI output and no network
  interface, so the bridge cannot see what is loaded or switched on. LEDs
  mirror the Remote's own button presses; if you switch an effect in the app,
  the LED for a plain effect button is out of step until you press it again.
  (The wah switch sends an explicit on/off, so it does not drift.)
- **Live screen.** Rig names, effect labels and the tuner display do not update.
- **Looper.**

## Requirements

- macOS (uses CoreMIDI through `python-rtmidi`; other platforms are untested).
- Python 3.
- The Remote powered by a PoE switch or injector (802.3af, mode A) on the same
  network as the computer. It draws about 1.5 W and gets its address by DHCP.
- **No hardware Profiler on that network while the bridge runs.** With two
  devices answering it, the Remote's session breaks.

## Setup

```sh
git clone <this repo> && cd kemper-remote-bridge
python3 -m venv .venv
./.venv/bin/pip install -r requirements.txt
./run.sh
```

The bridge finds the Remote by listening for its announcement, which it sends
every 10 seconds, so it can take that long to connect. The Remote's screen
then shows the recorded start-up layout. If you have more than one Remote, or
want to pin it, pass its address: `./run.sh <remote-ip>`.

macOS asks once whether your terminal may find devices on your local network;
the bridge cannot reach the Remote until that is allowed.

### Start at login (macOS)

```sh
./install-login-item.sh             # install and start
./install-login-item.sh uninstall   # stop and remove
```

This builds a small windowless app, `~/Applications/Kemper Remote Bridge.app`,
and a LaunchAgent that starts it at login. When macOS asks whether "Kemper
Remote Bridge" may find devices on your local network, click Allow. Output goes
to `~/Library/Logs/kemper-remote-bridge.log`.

The app wrapper is there for a reason: started directly in the background, an
unsigned Python is refused network access to the Remote ("No route to host")
even when Python is switched on under Privacy & Security → Local Network.

Stop the login item before using the Remote with a real Profiler, or before
running Rig Manager, which uses the same network port:
`launchctl bootout gui/$(id -u)/local.kemper-remote-bridge`.

### Profiler Native, standalone

Pref → Audio and MIDI Setup → MIDI Inputs → tick **Kemper Remote Bridge**.
(If Native's own "Profiler Native Virtual In" port exists when the bridge
starts, the bridge sends there directly instead.)

### Profiler Native in a DAW (Reaper example)

1. Enable "Kemper Remote Bridge" as a MIDI input device.
2. Put Profiler Native on the guitar track (CLAP passes MIDI CCs most directly).
3. Add a second track with MIDI input from Kemper Remote Bridge, armed, with
   input monitoring on.
4. Send that track's MIDI to the guitar track.

Tap tempo does nothing in the plugin; it follows the project tempo.

## Configuration

Everything is at the top of `bridge.py`:

- `BUTTONS` — Remote button → CC number.
- `MODULE_BUTTONS` — buttons that switch one effect module each (the rig
  buttons by default) and which module's on/off CC they send.
- `PEDALS`, `SHARED_PEDAL`, `PEDAL_SWITCH_BUTTON` — pedal mapping and the
  volume/wah switch.
- `WAH_BUTTON`, `WAH_MODULE_CC` — which button is the wah switch and which
  module it turns on and off (A = 17, B = 18, C = 19, D = 20, X = 22, MOD = 24).
  Set `WAH_BUTTON = None` to make button I a plain effect button again.
- `FX_COLOUR`, `FX_OFF_LEVEL` — colours of the effect-button LEDs.
- `LATCHED` — buttons that toggle on each press instead of sending
  press/release.

## How it works

See [PROTOCOL.md](PROTOCOL.md) for what is known about the link between a
Profiler and its Remote. In short: UDP discovery on port 5727, a TCP session on
the same port opened with the word `floorboard`, simple length-prefixed frames,
and payloads scrambled with a 32-bit LFSR whose seed each side sends in the
clear.

`tools/` has what was used to work that out:

- `relay.py` — sits between a Remote and a real Profiler and logs both
  directions. The Profiler must be cabled to a second network interface so the
  Remote can only see the relay.
- `kdump.py` — decodes a relay log to plaintext frames.

## Tested with

One Profiler Remote (software version 12869 as it reports itself), Profiler
Native standalone on macOS, and start-up frames recorded from a Profiler rack
on OS 14.2.2. Other firmware versions may differ.

## License

MIT. See [LICENSE](LICENSE).
