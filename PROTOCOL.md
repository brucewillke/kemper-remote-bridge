# Profiler ↔ Remote link: protocol notes

Worked out by observing one Profiler rack (OS 14.2.2) and one Profiler Remote
through a logging relay. Everything here is observation, not documentation from
the manufacturer; where something is a guess it says so.

Direction names: **P** = Profiler (or the bridge), **R** = Remote.

## 1. Discovery (UDP 5727)

Both directions use the "TagStream" encoding also used by Rig Manager
discovery: a 4-byte ASCII header (`DSCV`), then fields of
`[length byte, counting itself][4-char key][value]`, ended by a `0x00`.

- **R → broadcast, every 10 s**, from a new source port each time:

  ```
  DSCV  TYPE=2  MAC#=<AA:BB:CC:DD:EE:FF>  SWVS=<remote software version>
  ```

- **P → R, port 5727**, in answer to each announcement: the Profiler's full
  discovery reply (`NAME`, `SWVS`, `VSTR`, `MAC#`, `OWNR`, `APPR=PROFILINGAMP`,
  `TYPE=1`, `SER#`, `MGR#`, `DEF#`, `MGR2`, `FSET`, `SYNL`).

The Remote keeps announcing while a session is open and expects an answer every
time. Without answers it drops the session after about 40 seconds.

A reply with made-up `NAME`, `MAC#`, `OWNR`, `SER#` and GUIDs is accepted. A
reply with `TYPE=4` and only the first few fields was not; which field made the
difference was not isolated.

If the Remote hears two Profilers, its session fails shortly after the
handshake.

## 2. Session (TCP 5727, Remote connects to Profiler)

1. P sends its list of protocol GUIDs, one per line, ended by a line with `.`
   (the same greeting Rig Manager gets).
2. R sends `floorboard\r\n` (it does not wait for the greeting).
3. P answers `+floorboard\r\n`.

From here on both sides send frames:

```
AA  <len>  <type>  <payload ...>        len = 1 + payload length
```

4. P sends type `00`, payload `04 00`. R answers type `00`, payload `04 01`.
   (Unscrambled. Probably a protocol version.)
5. Each side sends type `28` with a 4-byte payload: its scrambler seed
   (unscrambled).

Every payload after a side's own `28` frame is scrambled with that side's seed.

## 3. Scrambling

A 32-bit Galois LFSR, mask `0xD0000001` (taps 32, 31, 29, 1).

```
state = seed as a big-endian 32-bit integer
for each payload byte:
    key   = state & 0xFF
    out   = byte XOR key
    state = (state >> 1) XOR (0xD0000001 if state & 1 else 0)
```

Only payload bytes clock the register; the `AA`, length and type bytes do not,
and frames without payload leave it untouched. The stream runs on across
frames for the whole session. This is obfuscation, not encryption: there is no
secret, and nothing authenticates either side.

The Remote's seeds seen so far always start `FD BC`; the bridge uses four
random bytes and that is accepted.

## 4. Frame types

Payloads are shown unscrambled.

### Both directions

| Type | Payload | Meaning |
| --- | --- | --- |
| `06` | – | Keepalive. P sends one per second, R roughly every 2 s. |
| `07` | – | Sent once by each side at the end of start-up. |
| `24` | 16 bytes | Exchanged once at start-up. Unknown. |
| `26` | 2 bytes | Exchanged four times at start-up. Unknown. |

### Profiler → Remote: firmware check

Right after the seeds, the Profiler checks the Remote's firmware. A bridge can
send these or not; the Remote answers either way.

| Type | Payload | Meaning |
| --- | --- | --- |
| `02` | `addr(4) len(4) FF FF FF FF` | Checksum request. R answers `02` with the same address and length and a 4-byte checksum. |
| `05` | `01 addr(3) 00` | Select a 256-byte page. R answers `05`. |
| `04` | `n` (0–7) | Read 32-byte block *n* of the page. R answers `04` with `n` + 32 bytes. |
| `03` | 16 bytes | Sent once after the reads. Unknown. |

### Profiler → Remote: LEDs

| Type | Payload | Meaning |
| --- | --- | --- |
| `20` | repeated `00 led level` | LED brightness, 0–255. Several LEDs per frame. |
| `21` | repeated `00 led r g b` | LED colour, for the RGB LEDs. |

LED numbers (names in quotes are from strings in the Profiler firmware):

| LED | What |
| --- | --- |
| `00`–`09` | Rig buttons 1–5, two LEDs each ("FLB_n_A", "FLB_n_B"). The rack lights the odd one of the selected rig. |
| `0A`–`11` | Effect buttons I–IIII, white LEDs, positions A and B ("FLB_STOMP_n_A/B"). |
| `12` | TAP (the rack blinks it at the tempo). |
| `13` | LOOPER. |
| `14` | TUNER. |
| `15`–`17` | Tuner indicators, right / middle / left ("FLB_TUNER_R/M/L"). |
| `18` | Not on a button; the rack keeps it white. Possibly the LCD backlight colour. |
| `19`–`20` | Effect buttons I–IIII, RGB LEDs, positions A and B ("FLB_RGB_STOMP_n_A/B"). |
| `21`–`2A` | Set once at start-up; probably global brightness and colour settings. Not mapped. |

### Profiler → Remote: screen

Types `10`, `11`, `13`–`17` and `1A`–`1F` draw the screen. `1D` carries text:
a six-byte header followed by plain ASCII. The rest (rectangles, fonts,
positions, the refresh sequence) has not been worked out; the bridge replays a
recorded sequence.

### Remote → Profiler

| Type | Payload | Meaning |
| --- | --- | --- |
| `0B` | `00 id state` | Button or switch. `state` 1 = down, 0 = up. |
| `0C` | `input hi lo` | Analog input (expression pedal) position, 16 bits. A connected pedal on input `00` ran from `0000` at heel to about `EA00` at toe. |
| `27` | 3 bytes | Sent twice at start-up. Unknown. |

Button ids:

| id | Button |
| --- | --- |
| `00`–`04` | Rig 1–5 |
| `05` | TAP |
| `06`, `07` | Bank up, bank down |
| `08`–`0B` | Effect I, II, III, IIII |
| `0C` | LOOPER |
| `0D` | TUNER |
| `18`–`1B` | Reported once at start-up; probably the pedal/switch jacks. |

## 5. Other observations

- The Remote takes a DHCP lease and answers ping.
- It has a telnet console on TCP 23 that prints a banner and a prompt and did
  not react to `help`.
- It negotiates PoE class 1 and drew about 1.5 W.
