#!/usr/bin/env python3
"""Kemper Profiler Remote -> MIDI bridge.

Pretends to be a Profiler to a hardware Profiler Remote on the LAN, and turns
its button presses into MIDI control changes for Profiler Native (or any other
MIDI destination).

The Remote's screen and LEDs are brought up by replaying a start-up sequence
recorded from a real rack (startup.json); the screen is static after that,
and the LEDs are driven by the bridge from button presses.

usage: bridge.py [REMOTE_IP] [--log FILE] [--midi-port NAME] [--seconds N]

Without REMOTE_IP the bridge uses the first Remote it hears announcing itself.
"""
import argparse
import json
import os
import select
import socket
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from kscr import Scrambler  # noqa: E402

PORT = 5727
GREETING = (
    b"{77DB6B28-785E-4641-B840-42F0F06A11FC}\r\n"
    b"{369F50E7-750B-459A-BAEE-85ADD3F3798D}\r\n"
    b"{2490272E-CD92-4DBA-AE32-E8AF37ED3B0A}\r\n"
    b"{774CDB9E-74ED-4740-AF09-AC96B3A69A11}\r\n"
    b".\r\n"
)
NATIVE_PORT = "Profiler Native Virtual In"

# What the bridge tells the Remote about itself in discovery replies. The
# Remote needs a Profiler-shaped answer; the name, MAC, serial and GUIDs are
# made up. SWVS/VSTR/FSET are what a rack on OS 14.2.2 reports.
IDENTITY = [
    ("NAME", "Remote Bridge"),
    ("SWVS", "68644"),
    ("VSTR", "Release: 14.2.2.68644"),
    ("MAC#", "020000000001"),
    ("OWNR", "Bridge"),
    ("APPR", "PROFILINGAMP"),
    ("TYPE", "1"),
    ("SER#", "BRIDGE00001"),
    ("MGR#", "{00000000-0000-4000-8000-000000000001}"),
    ("DEF#", "{00000000-0000-4000-8000-000000000002}"),
    ("MGR2", "{00000000-0000-4000-8000-000000000003}"),
    ("FSET", "8SMLPOEB"),
    ("SYNL", "1"),
]


def tagstream(header, fields):
    """Kemper discovery encoding: 4-byte header, then [len incl. itself][key+value]..., 0."""
    out = header
    for key, value in fields:
        body = (key + value).encode("latin1")
        out += bytes([len(body) + 1]) + body
    return out + b"\x00"

# Remote button id -> (name, CC number). Button ids are as sent by the Remote
# in type-0x0b frames; CC numbers follow the Kemper hardware MIDI map, which
# the Profiler Native manual says it shares.
BUTTONS = {
    0x00: ("RIG 1", None),
    0x01: ("RIG 2", None),
    0x02: ("RIG 3", None),
    0x03: ("RIG 4", None),
    0x04: ("RIG 5", None),
    0x05: ("TAP", 30),
    0x06: ("BANK UP", 48),
    0x07: ("BANK DOWN", 49),
    0x08: ("FX I", 75),
    0x09: ("FX II", 76),
    0x0A: ("FX III", 77),
    0x0B: ("FX IIII", 78),
    0x0C: ("LOOPER", None),
    0x0D: ("TUNER", 31),
}
# Buttons that latch: each press flips the state and sends 127 or 0, and the
# release is ignored. Profiler Native shows the tuner only while CC 31 is on.
LATCHED = {0x0D}
# Buttons that switch one effect module each. Every press sends an explicit
# on (127) or off (0), so the button's LED shows what was last sent and cannot
# drift the way a toggle would. Profiler Native ignores the hardware's
# rig-select messages, so the five rig buttons are used for this.
# button -> (module name, module on/off CC)
MODULE_BUTTONS = {
    0x00: ("B", 18),
    0x01: ("C", 19),
    0x02: ("D", 20),
    0x03: ("X", 22),
    0x04: ("MOD", 24),
}
# Remote pedal input (first byte of a type-0x0c frame) -> CC number.
PEDALS = {
    0x00: ("PEDAL 1", 7),  # volume
}
PEDAL_FULL_SCALE = 0xEA00  # highest raw value seen from a pedal at toe-down

# One pedal shared between volume and wah, like the hardware Profiler does.
# Profiler Native reports nothing back, so the bridge cannot see whether a wah
# is on; this Remote button flips the pedal between the two jobs instead.
SHARED_PEDAL = 0x00
PEDAL_SWITCH_BUTTON = 0x0C  # LOOPER
CC_WAH = 1
CC_VOLUME = 7
# Wah button: switches the wah's module on or off explicitly (so it cannot
# drift out of step with the app) and moves the pedal with it. While set, this
# button no longer sends its normal effect-button CC.
WAH_BUTTON = 0x08  # FX I
WAH_MODULE_CC = 17  # module A on/off (B=18, C=19, D=20, X=22, MOD=24)

# Remote LED numbers (type-0x20 frames: [00, led, brightness 0..255]).
LED_RIG = {0x00: 0x01, 0x01: 0x03, 0x02: 0x05, 0x03: 0x07, 0x04: 0x09}  # button -> LED
# Each effect button has an A and a B position, each with a white LED and an
# RGB LED (names from the Profiler firmware: FLB_STOMP_n_A/B, FLB_RGB_STOMP_n_A/B).
# button -> (white A, white B, RGB A, RGB B)
LED_FX = {
    0x08: (0x0A, 0x0B, 0x19, 0x1A),
    0x09: (0x0C, 0x0D, 0x1B, 0x1C),
    0x0A: (0x0E, 0x0F, 0x1D, 0x1E),
    0x0B: (0x10, 0x11, 0x1F, 0x20),
}
# LED 0x18 is not an effect LED (the rack keeps it white; probably the LCD colour).
# Colour shown on each effect button's RGB LED (rrggbb). Edit to taste.
FX_COLOUR = {0x08: "ff5000", 0x09: "00be00", 0x0A: "0050ff", 0x0B: "960000"}
FX_OFF_LEVEL = 0x28  # RGB LED brightness while the effect is off (0 = dark)
LED_TAP = 0x12
LED_BY_BUTTON = {0x0C: 0x13, 0x0D: 0x14}  # looper, tuner
LED_TUNER_METER = (0x15, 0x16, 0x17)  # flat / sharp indicator LEDs by the tuner
CONTROL_PORT = 5728  # localhost UDP: "led <n> <level>" / "col <n> <rrggbb>" for experiments
MIDI_CHANNEL = 0  # 0 = channel 1


class Midi:
    def __init__(self, want):
        self.out = None
        self.name = None
        try:
            import rtmidi
        except ImportError:
            print("python-rtmidi not installed: MIDI disabled, logging only")
            return
        self.out = rtmidi.MidiOut()
        ports = self.out.get_ports()
        target = want or NATIVE_PORT
        for i, p in enumerate(ports):
            if target.lower() in p.lower():
                self.out.open_port(i)
                self.name = p
                break
        else:
            # Nothing to connect to: publish our own port for apps to pick.
            self.name = "Kemper Remote Bridge"
            self.out.open_virtual_port(self.name)
        print(f"MIDI out: {self.name}")

    def cc(self, number, value):
        if self.out:
            self.out.send_message([0xB0 | MIDI_CHANNEL, number, value])


class Session:
    """One TCP connection from the Remote."""

    def __init__(self, sock, capture, midi, log):
        self.sock = sock
        self.midi = midi
        self.log = log
        self.rx = b""
        self.state = "hello"
        self.tx_scr = None
        self.rx_scr = None
        self.t0 = time.time()
        self.pending = list(capture["init"])  # [dt, type, hex]
        self.init_start = None
        self.last_keepalive = 0.0
        self.pedal_pos = {}  # pedal id -> last 0..127 position
        self.wah_mode = False
        self.latched = {}  # button id -> current on/off for LATCHED buttons
        self.fx_on = {}  # effect button id -> on/off as mirrored from presses
        self.module_on = {}  # module button id -> on/off as last sent
        sock.sendall(GREETING)

    def send(self, ftype, payload=b"", clear=False):
        if not clear and payload:
            payload = self.tx_scr.xor(payload)
        self.sock.sendall(bytes([0xAA, len(payload) + 1, ftype]) + payload)

    def led(self, number, level):
        if self.state == "run":
            self.send(0x20, bytes([0x00, number, level]))

    def led_colour(self, number, rgb):
        if self.state == "run":
            self.send(0x21, bytes([0x00, number]) + rgb)

    def show_fx_leds(self):
        """Light each effect button from the bridge's own idea of its state."""
        for button, (white_a, white_b, rgb_a, rgb_b) in LED_FX.items():
            on = self.wah_mode if button == WAH_BUTTON else self.fx_on.get(button, False)
            self.led_colour(rgb_a, bytes.fromhex(FX_COLOUR[button]))
            self.led(rgb_a, 0xFF if on else FX_OFF_LEVEL)
            self.led(white_a, 0xFF if on else 0x00)
            self.led(white_b, 0x00)  # B position unused
            self.led(rgb_b, 0x00)

    def show_module_leds(self):
        for button, number in LED_RIG.items():
            self.led(number - 1, 0x00)  # the button's other LED
            self.led(number, 0xFF if self.module_on.get(button, False) else 0x00)

    def feed(self, data):
        self.rx += data
        while self.rx:
            if self.rx[0] != 0xAA:
                i = self.rx.find(b"\n")
                if i < 0:
                    return
                line, self.rx = self.rx[: i + 1], self.rx[i + 1 :]
                self.on_line(line.strip())
                continue
            if len(self.rx) < 2 or len(self.rx) < 2 + self.rx[1]:
                return
            n = self.rx[1]
            ftype, payload = self.rx[2], self.rx[3 : 2 + n]
            self.rx = self.rx[2 + n :]
            self.on_frame(ftype, payload)

    def on_line(self, line):
        self.log("line", text=line.decode("latin1"))
        if line == b"floorboard":
            self.sock.sendall(b"+floorboard\r\n")
            self.send(0x00, b"\x04\x00", clear=True)
            self.state = "wait_ack"
        else:
            self.sock.sendall(b"-NO\r\n")

    def on_frame(self, ftype, payload):
        if ftype == 0x28 and self.rx_scr is None:
            self.rx_scr = Scrambler(payload)
            self.log("remote_seed", hex=payload.hex())
            return
        if self.rx_scr is None:
            self.log("rx_clear", type=ftype, hex=payload.hex())
            if ftype == 0x00 and self.state == "wait_ack":
                seed = os.urandom(4)
                self.tx_scr = Scrambler(seed)
                self.send(0x28, seed, clear=True)
                self.state = "run"
                self.init_start = time.time()
            return
        if payload:
            payload = self.rx_scr.xor(payload)
        if ftype == 0x06:
            return
        if ftype == 0x0B and len(payload) == 3:
            if payload[1] >= 0x18:  # jack/switch status reported at connect
                self.log("status", id=payload[1], state=payload[2])
            else:
                self.on_button(payload[1], payload[2])
            return
        if ftype == 0x0C and len(payload) == 3:
            self.on_pedal(payload[0], payload[1] << 8 | payload[2])
            return
        if ftype != 0x04:  # firmware-check replies are bulky and uninteresting
            self.log("rx", type=f"{ftype:02x}", hex=payload.hex())

    def on_button(self, button, state):
        name, cc = BUTTONS.get(button, (None, None))
        self.log("button", id=button, name=name, state=state, cc=cc)
        print(f"button {button:#04x} {name or '?':10s} {'down' if state else 'up'}"
              + (f"  -> CC {cc} = {1 if state else 0}" if cc is not None else ""))
        if button in LED_BY_BUTTON and button not in LATCHED and button != PEDAL_SWITCH_BUTTON:
            self.led(LED_BY_BUTTON[button], 0xFF if state else 0x00)
        if button == 0x05:
            self.led(LED_TAP, 0xFF if state else 0x00)
        if button in MODULE_BUTTONS:
            if state:
                module, module_cc = MODULE_BUTTONS[button]
                on = not self.module_on.get(button, False)
                self.module_on[button] = on
                self.midi.cc(module_cc, 127 if on else 0)
                self.show_module_leds()
                print(f"module {module} {'on' if on else 'off'}")
            return
        if button in LED_FX and button != WAH_BUTTON and state:
            # Native toggles these itself and reports nothing back, so this
            # mirrors presses only; a click in the app puts the LED out of step.
            self.fx_on[button] = not self.fx_on.get(button, False)
            self.show_fx_leds()
        if button == WAH_BUTTON:
            if state:
                on = not self.wah_mode
                self.midi.cc(WAH_MODULE_CC, 127 if on else 0)
                self.set_wah_mode(on)
            return
        if cc is not None and button in LATCHED:
            if state:
                on = not self.latched.get(button, False)
                self.latched[button] = on
                self.midi.cc(cc, 127 if on else 0)
                if button in LED_BY_BUTTON:
                    self.led(LED_BY_BUTTON[button], 0xFF if on else 0x00)
                print(f"{name} {'on' if on else 'off'}")
        elif cc is not None:
            self.midi.cc(cc, 1 if state else 0)
        if button == PEDAL_SWITCH_BUTTON and state:
            self.set_wah_mode(not self.wah_mode)

    def set_wah_mode(self, on):
        """Hand the shared pedal to the wah (volume parked at full) or back to volume
        (wah parked at heel, where a 'Bypass @ Heel' wah switches itself off)."""
        self.wah_mode = on
        position = self.pedal_pos.get(SHARED_PEDAL, 0)
        if on:
            self.midi.cc(CC_VOLUME, 127)
            self.midi.cc(CC_WAH, position)
        else:
            self.midi.cc(CC_WAH, 0)
            self.midi.cc(CC_VOLUME, position)
        self.show_fx_leds()
        if PEDAL_SWITCH_BUTTON in LED_BY_BUTTON:
            self.led(LED_BY_BUTTON[PEDAL_SWITCH_BUTTON], 0xFF if on else 0x00)
        self.log("pedal_mode", wah=on, position=position)
        print(f"pedal is now {'WAH' if on else 'VOLUME'}")

    def on_pedal(self, pedal, raw):
        name, cc = PEDALS.get(pedal, (None, None))
        if cc is None:
            self.log("pedal", id=pedal, raw=raw)
            return
        if pedal == SHARED_PEDAL:
            cc = CC_WAH if self.wah_mode else CC_VOLUME
        value = min(127, raw * 127 // PEDAL_FULL_SCALE)
        if self.pedal_pos.get(pedal) != value:
            self.pedal_pos[pedal] = value
            self.log("pedal", id=pedal, raw=raw, cc=cc, value=value)
            self.midi.cc(cc, value)

    def tick(self):
        now = time.time()
        if self.state != "run":
            return
        while self.pending and now - self.init_start >= self.pending[0][0]:
            _, ftype, hexpayload = self.pending.pop(0)
            self.send(ftype, bytes.fromhex(hexpayload))
            if not self.pending:
                self.log("init_done")
                print("start-up replay sent")
                self.show_fx_leds()
                self.show_module_leds()
                for number in (*LED_BY_BUTTON.values(), *LED_TUNER_METER):
                    self.led(number, 0x00)
        if now - self.last_keepalive >= 1.0:
            self.send(0x06)
            self.last_keepalive = now


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("remote_ip", nargs="?", default=None,
                    help="the Remote's address; omit to use the first Remote that announces itself")
    ap.add_argument("--log", default=None)
    ap.add_argument("--midi-port", default=None)
    ap.add_argument("--seconds", type=float, default=0, help="stop after N seconds (0 = run forever)")
    args = ap.parse_args()

    here = os.path.dirname(os.path.abspath(__file__))
    capture = json.load(open(os.path.join(here, "startup.json")))
    identity = tagstream(b"DSCV", IDENTITY)
    logf = open(args.log, "a", buffering=1) if args.log else None
    t0 = time.time()

    def log(kind, **kw):
        if logf:
            kw.update(t=round(time.time() - t0, 3), kind=kind)
            logf.write(json.dumps(kw) + "\n")

    midi = Midi(args.midi_port)

    udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    udp.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    udp.bind(("", PORT))
    lsn = socket.socket()
    lsn.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    lsn.bind(("", PORT))
    lsn.listen(2)
    ctl = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    ctl.bind(("127.0.0.1", CONTROL_PORT))
    remote_ip = args.remote_ip
    print(f"waiting for {'the Remote at ' + remote_ip if remote_ip else 'a Remote'} (announces every 10 s)")

    session = None
    while not args.seconds or time.time() - t0 < args.seconds:
        socks = [udp, lsn, ctl] + ([session.sock] if session else [])
        r, _, _ = select.select(socks, [], [], 0.02)
        for s in r:
            if s is udp:
                d, a = udp.recvfrom(4096)
                # Answer every announcement; the Remote drops the session
                # after ~40 s without replies.
                if remote_ip is None and d.startswith(b"DSCV") and b"TYPE2" in d:
                    remote_ip = a[0]
                    print(f"found a Remote at {remote_ip}")
                if a[0] == remote_ip and d.startswith(b"DSCV"):
                    try:
                        udp.sendto(identity, (remote_ip, PORT))
                    except OSError as e:
                        # macOS answers "No route to host" when this program has not
                        # been allowed under Privacy & Security > Local Network.
                        print(f"cannot reach the Remote at {remote_ip}: {e} "
                              "(on macOS, allow this program under Privacy & Security > "
                              "Local Network; see README, 'Start at login')")
            elif s is ctl:
                words = ctl.recvfrom(256)[0].decode("ascii", "replace").split()
                try:
                    if session and words[0] == "led":
                        session.led(int(words[1], 0), int(words[2], 0))
                    elif session and words[0] == "col":
                        session.led_colour(int(words[1], 0), bytes.fromhex(words[2]))
                except (IndexError, ValueError):
                    pass
            elif s is lsn:
                c, a = lsn.accept()
                if a[0] != remote_ip:
                    c.close()
                    continue
                if session:
                    session.sock.close()
                c.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                session = Session(c, capture, midi, log)
                log("accept", port=a[1])
                print("Remote connected")
            else:
                try:
                    d = s.recv(65536)
                except OSError:
                    d = b""
                if not d:
                    log("close")
                    print("Remote disconnected")
                    session.sock.close()
                    session = None
                    continue
                session.feed(d)
        if session:
            try:
                session.tick()
            except OSError:
                log("close")
                print("Remote disconnected (send failed)")
                session.sock.close()
                session = None


if __name__ == "__main__":
    main()
