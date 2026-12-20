# /// script
# requires-python = ">=3.11"
# dependencies = ["mcp>=2"]
# ///
"""MCP server for controlling a Behringer WING (Compact) over OSC (UDP 2223)."""

import os
import socket
import struct
import threading

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

DESK_IP = os.environ.get("WING_IP", "192.168.1.1")
DESK_PORT = int(os.environ.get("WING_OSC_PORT", "2223"))
MAX_DB = float(os.environ.get("WING_MAX_DB", "0"))  # safety ceiling for set_fader
TIMEOUT = 1.0

# Strip type -> number of strips on the WING
STRIPS = {"ch": 40, "aux": 8, "bus": 16, "main": 4, "mtx": 8, "dca": 16}

mcp = MCPServer("wing")
_lock = threading.Lock()


# --- minimal OSC -----------------------------------------------------------


def _pad(b: bytes) -> bytes:
    return b + b"\0" * (4 - len(b) % 4)


def _encode(address: str, *args) -> bytes:
    tags, data = ",", b""
    for a in args:
        if isinstance(a, str):
            tags += "s"
            data += _pad(a.encode())
        elif isinstance(a, int):
            tags += "i"
            data += struct.pack(">i", a)
        elif isinstance(a, float):
            tags += "f"
            data += struct.pack(">f", a)
    return _pad(address.encode()) + _pad(tags.encode()) + data


def _read_str(buf: bytes, pos: int) -> tuple[str, int]:
    end = buf.index(b"\0", pos)
    s = buf[pos:end].decode(errors="replace")
    return s, pos + (end - pos) // 4 * 4 + 4


def _decode(buf: bytes) -> tuple[str, list]:
    address, pos = _read_str(buf, 0)
    tags, pos = _read_str(buf, pos)
    args = []
    for t in tags[1:]:
        if t == "s":
            s, pos = _read_str(buf, pos)
            args.append(s)
        elif t == "f":
            args.append(struct.unpack(">f", buf[pos : pos + 4])[0])
            pos += 4
        elif t == "i":
            args.append(struct.unpack(">i", buf[pos : pos + 4])[0])
            pos += 4
    return address, args


def _send(address: str, *args, expect_reply: bool = True) -> list | None:
    """Send an OSC message. With no args it is a query; returns the reply's args."""
    with _lock, socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.settimeout(TIMEOUT)
        s.sendto(_encode(address, *args), (DESK_IP, DESK_PORT))
        if not expect_reply:
            return None
        while True:
            try:
                data, _ = s.recvfrom(4096)
            except socket.timeout:
                raise ToolError(f"No reply from WING at {DESK_IP} for {address}")
            addr, reply = _decode(data)
            if addr == address:
                return reply


def _get(address: str) -> list:
    return _send(address)


def _set(address: str, value) -> list:
    _send(address, value, expect_reply=False)
    return _get(address)


# --- helpers ---------------------------------------------------------------


def _path(strip: str, n: int) -> str:
    strip = strip.lower()
    if strip not in STRIPS:
        raise ToolError(f"strip must be one of {list(STRIPS)}")
    if not 1 <= n <= STRIPS[strip]:
        raise ToolError(f"{strip} number must be 1-{STRIPS[strip]}")
    return f"/{strip}/{n}"


def _db(reply: list) -> str:
    # fader reply: [display string, normalised 0-1, dB]
    return reply[0]


def _state(base: str) -> dict:
    info = {
        "name": _get(f"{base}/name")[0],
        "fader_db": _db(_get(f"{base}/fdr")),
        "muted": _get(f"{base}/mute")[0] == "1",
    }
    if base.startswith("/ch/"):
        info["linked_to_source"] = _get(f"{base}/clink")[0] == "1"
    return info


# --- tools -----------------------------------------------------------------


@mcp.tool()
def get_strip(strip: str, number: int) -> dict:
    """Read a strip's name, fader level (dB), mute and (channels only) source-link state.

    strip: ch (1-40), aux (1-8), bus (1-16), main (1-4), mtx (1-8) or dca (1-16).
    """
    return _state(_path(strip, number))


@mcp.tool()
def list_channels(first: int = 1, last: int = 40) -> list[dict]:
    """Read name, fader (dB) and mute for input channels first..last."""
    return [{"ch": n, **_state(_path("ch", n))} for n in range(first, last + 1)]


@mcp.tool()
def set_fader(strip: str, number: int, db: float) -> dict:
    """Set a fader in dB. Use -144 or lower for fully down (-oo).

    Refuses levels above the safety ceiling (WING_MAX_DB, default 0 dB).
    Returns the level read back from the desk.
    """
    if db > MAX_DB:
        raise ToolError(f"{db} dB is above the safety ceiling of {MAX_DB} dB")
    base = _path(strip, number)
    value = "-oo" if db <= -144 else f"{db:g}"
    return {"fader_db": _db(_set(f"{base}/fdr", value))}


@mcp.tool()
def set_mute(strip: str, number: int, muted: bool) -> dict:
    """Mute (True) or unmute (False) a strip. Returns the state read back."""
    base = _path(strip, number)
    reply = _set(f"{base}/mute", 1 if muted else 0)
    return {"muted": reply[0] == "1"}


@mcp.tool()
def set_name(strip: str, number: int, name: str) -> dict:
    """Rename a strip (max 16 characters). Returns the name read back.

    On channels linked to their source, the desk shows the source's name instead;
    the result flags this.
    """
    if len(name) > 16:
        raise ToolError("WING names are limited to 16 characters")
    base = _path(strip, number)
    result = {"name": _set(f"{base}/name", name)[0]}
    if base.startswith("/ch/") and _get(f"{base}/clink")[0] == "1":
        result["warning"] = (
            "Channel is linked to its source, so the desk shows the source name."
        )
    return result


# --- extended tools --------------------------------------------------------


def _level(db: float | None) -> str:
    """Validate a dB level against the safety ceiling and format it for the desk."""
    if db > MAX_DB:
        raise ToolError(f"{db} dB is above the safety ceiling of {MAX_DB} dB")
    return "-oo" if db <= -144 else f"{db:g}"


def _apply(base: str, values: dict) -> dict:
    """Set each suffix -> value under base (skipping None) and return read-backs."""
    out = {}
    for suffix, value in values.items():
        if value is None:
            continue
        if isinstance(value, bool):
            value = int(value)
        elif isinstance(value, float):
            value = f"{value:g}"
        out[suffix] = _set(f"{base}/{suffix}", value)[0]
    return out


@mcp.tool()
def set_send(
    channel: int,
    bus: int,
    level_db: float | None = None,
    on: bool | None = None,
    mode: str | None = None,
) -> dict:
    """Set an input channel's send to a bus (1-16).

    level_db: send level (capped at the safety ceiling; -144 or lower = -oo).
    on: switch the send on/off. mode: "PRE" or "POST".
    """
    base = f"{_path('ch', channel)}/send/{bus}"
    if not 1 <= bus <= 16:
        raise ToolError("bus must be 1-16")
    if mode is not None and mode.upper() not in ("PRE", "POST"):
        raise ToolError('mode must be "PRE" or "POST"')
    return _apply(
        base,
        {
            "lvl": None if level_db is None else _level(level_db),
            "on": on,
            "mode": None if mode is None else mode.upper(),
        },
    )


@mcp.tool()
def set_colour(strip: str, number: int, colour: int) -> dict:
    """Set a strip's colour (1-18, the desk's colour-picker order).

    Known on this desk: 3 purple, 7 yellow, 9 red, 14 white.
    """
    if not 1 <= colour <= 18:
        raise ToolError("colour must be 1-18")
    return _apply(_path(strip, number), {"col": colour})


@mcp.tool()
def set_pan(strip: str, number: int, pan: float) -> dict:
    """Pan a strip: -100 (left) to +100 (right), 0 = centre."""
    if not -100 <= pan <= 100:
        raise ToolError("pan must be -100 to 100")
    return _apply(_path(strip, number), {"pan": float(pan)})


@mcp.tool()
def set_hpf(
    strip: str, number: int, freq_hz: float | None = None, on: bool | None = None
) -> dict:
    """Set a strip's high-pass (low-cut) filter frequency and/or switch it on/off."""
    return _apply(_path(strip, number), {"flt/lcf": freq_hz, "flt/lc": on})


@mcp.tool()
def set_eq(
    strip: str,
    number: int,
    band: str,
    freq_hz: float | None = None,
    gain_db: float | None = None,
    q: float | None = None,
    eq_on: bool | None = None,
) -> dict:
    """Set one EQ band. band: "low" (shelf), "1"-"4" (peaks) or "high" (shelf).

    Shelves ignore q. eq_on switches the whole EQ on/off.
    """
    key = {"low": "l", "l": "l", "high": "h", "h": "h"}.get(band.lower(), band)
    if key not in ("l", "h", "1", "2", "3", "4"):
        raise ToolError('band must be "low", "1"-"4" or "high"')
    vals = {f"eq/{key}f": freq_hz, f"eq/{key}g": gain_db, "eq/on": eq_on}
    if key not in ("l", "h"):
        vals[f"eq/{key}q"] = q
    return _apply(_path(strip, number), vals)


@mcp.tool()
def set_gate(
    channel: int,
    on: bool | None = None,
    threshold_db: float | None = None,
    range_db: float | None = None,
) -> dict:
    """Set an input channel's gate: on/off, threshold (dB) and range (dB)."""
    return _apply(
        _path("ch", channel),
        {"gate/thr": threshold_db, "gate/range": range_db, "gate/on": on},
    )


@mcp.tool()
def set_comp(
    strip: str,
    number: int,
    on: bool | None = None,
    threshold_db: float | None = None,
    ratio: float | None = None,
    attack_ms: float | None = None,
    release_ms: float | None = None,
    makeup_db: float | None = None,
) -> dict:
    """Set a strip's compressor: on/off, threshold, ratio, attack, release, make-up gain."""
    return _apply(
        _path(strip, number),
        {
            "dyn/thr": threshold_db,
            "dyn/ratio": ratio,
            "dyn/att": attack_ms,
            "dyn/rel": release_ms,
            "dyn/gain": makeup_db,
            "dyn/on": on,
        },
    )


@mcp.tool()
def set_fx(slot: int, model: str | None = None, mix_pct: float | None = None) -> dict:
    """Load an FX model into slot 1-16 and/or set its wet mix (%).

    Known models: PLATE, ROOM, ST-DL (stereo delay). "NONE" empties the slot.
    """
    if not 1 <= slot <= 16:
        raise ToolError("slot must be 1-16")
    result = _apply(
        f"/fx/{slot}",
        {"mdl": None if model is None else model.upper(), "fxmix": mix_pct},
    )
    if model is not None and result["mdl"] != model.upper():
        result["warning"] = f"Desk did not accept model {model!r}"
    return result


@mcp.tool()
def set_insert(
    strip: str,
    number: int,
    position: str,
    fx_slot: int | None = None,
    on: bool | None = None,
) -> dict:
    """Put an FX slot on a strip's insert. position: "pre" or "post".

    fx_slot: 1-16, or 0 to clear the insert.
    """
    if position not in ("pre", "post"):
        raise ToolError('position must be "pre" or "post"')
    ins = None if fx_slot is None else ("NONE" if fx_slot == 0 else f"FX{fx_slot}")
    return _apply(f"{_path(strip, number)}/{position}ins", {"ins": ins, "on": on})


@mcp.tool()
def set_main(strip: str, number: int, on: bool, main: int = 1) -> dict:
    """Assign (on=True) or unassign a strip to/from main 1-4."""
    if not 1 <= main <= 4:
        raise ToolError("main must be 1-4")
    return _apply(f"{_path(strip, number)}/main/{main}", {"on": on})


# --- surface: custom layers and user buttons --------------------------------

LAYER_TYPES = {
    "ch": "CH",
    "aux": "AUX",
    "bus": "BUS",
    "main": "MAIN",
    "mtx": "MTX",
    "dca": "DCA",
}
BUTTON_MODES = (
    "OFF",
    "MUTE",
    "SOLO",
    "INS1",
    "INS2",
    "MGRP",
    "DCAMUTE",
    "SOF",
    "SPILL",
    "FXPAR",
    "DAWBTN",
    "DAWENC",
    "CHPAGE",
    "PAGE",
    "FDRPAGE",
    "VIEWPAGE",
    "OTHER",
    "GPIO",
    "FSTART",
    "SHOWCTL",
    "SCENES",
    "MIDICCT",
    "MIDICCP",
    "MIDINT",
    "MIDINP",
    "MIDIPGM",
    "USBPR",
    "SDRECA",
    "SESSIONA",
    "MARKERA",
    "SDRECB",
    "SESSIONB",
    "MARKERB",
)


def _layer_base(section: str, layer: int) -> str:
    section = section.upper()
    if section not in ("L", "C", "R"):
        raise ToolError('section must be "L", "C" or "R"')
    if not 1 <= layer <= 7:
        raise ToolError("layer must be 1-7")
    return f"/$ctl/layer/{section}/{layer}"


def _slot_value(base: str) -> str:
    t = _get(f"{base}/type")[0]
    return "off" if t == "OFF" else f"{t.lower()}{_get(f'{base}/i')[0]}"


@mcp.tool()
def get_layer(section: str, layer: int) -> dict:
    """Read a fader layer: its name and what is in each of its 24 slots.

    section: "L" (left), "C" (centre) or "R" (right). layer: 1-7.
    Slots read like "ch3", "bus11", "dca1" or "off".
    """
    base = _layer_base(section, layer)
    return {
        "name": _get(f"{base}/name")[0],
        "slots": {n: _slot_value(f"{base}/{n}") for n in range(1, 25)},
    }


@mcp.tool()
def set_layer(
    section: str,
    layer: int,
    strips: list[str] | None = None,
    name: str | None = None,
    clear_rest: bool = False,
) -> dict:
    """Set which strips appear on a fader layer, in order from slot 1.

    strips: e.g. ["ch1", "ch2", "bus11", "dca1", "off"]; "off" leaves a slot empty.
    Strip types: ch, aux, bus, main, mtx, dca.
    clear_rest: empty every slot after the last one given (up to 24).
    name: rename the layer.
    """
    base = _layer_base(section, layer)
    strips = strips or []
    if len(strips) > 24:
        raise ToolError("a layer has 24 slots")
    out = {}
    if name is not None:
        out["name"] = _set(f"{base}/name", name)[0]
    targets = list(strips) + (["off"] * (24 - len(strips)) if clear_rest else [])
    for n, strip in enumerate(targets, start=1):
        slot = f"{base}/{n}"
        strip = strip.strip().lower()
        if strip == "off":
            _set(f"{slot}/type", "OFF")
            _set(f"{slot}/i", 0)  # the surface still shows the old strip otherwise
        else:
            kind = strip.rstrip("0123456789")
            num = strip[len(kind) :]
            if kind not in LAYER_TYPES or not num:
                raise ToolError(f'bad strip "{strip}": use e.g. ch1, bus3, dca2 or off')
            _path(kind, int(num))  # range check
            _set(f"{slot}/type", LAYER_TYPES[kind])
            _set(f"{slot}/i", int(num))
        out[n] = _slot_value(slot)
    return out


def _button_base(page: int, button: int, position: str) -> str:
    if not 1 <= page <= 16:
        raise ToolError("page must be 1-16")
    if not 1 <= button <= 4:
        raise ToolError("button must be 1-4")
    if position not in ("bu", "bd"):
        raise ToolError('position must be "bu" (upper) or "bd" (lower)')
    return f"/$ctl/user/{page}/{button}/{position}"


@mcp.tool()
def set_user_button(
    page: int,
    button: int,
    mode: str,
    position: str = "bu",
    name: str | None = None,
    params: dict[str, str] | None = None,
) -> dict:
    """Assign a custom-control button on a user page.

    page: 1-16, button: 1-4, position: "bu" (upper) or "bd" (lower).
    mode: one of the desk's button modes (OFF, MUTE, SOLO, FXPAR, SCENES, ...).
    params: extra settings that appear for that mode, e.g. FXPAR uses
    {"fx": "FX2", "par": "1"}. Set the mode first; the desk then exposes them.
    Returns the read-back, including the desk's own function name ($fname).
    """
    mode = mode.upper()
    if mode not in BUTTON_MODES:
        raise ToolError(f"mode must be one of {list(BUTTON_MODES)}")
    base = _button_base(page, button, position)
    out = {"mode": _set(f"{base}/mode", mode)[0]}
    for key, value in (params or {}).items():
        out[key] = _set(f"{base}/{key}", value)[0]
    if name is not None:
        out["name"] = _set(f"{base}/name", name)[0]
    out["function"] = _get(f"{base}/$fname")[0].lstrip("|")
    return out


@mcp.tool()
def set_tap_button(
    page: int, button: int, fx_slot: int, position: str = "bu", name: str = "TAP"
) -> dict:
    """Make a user-page button a tap tempo for a delay in FX slot 1-16.

    Points the button at the effect's first parameter (its time).
    """
    if not 1 <= fx_slot <= 16:
        raise ToolError("fx_slot must be 1-16")
    return set_user_button(
        page, button, "FXPAR", position, name, {"fx": f"FX{fx_slot}", "par": "1"}
    )


@mcp.tool()
def osc_get(path: str) -> list:
    """Read any WING OSC parameter, e.g. "/ch/1/eq/1f". Returns the raw reply args."""
    return _get(path)


@mcp.tool()
def osc_set(path: str, value: str) -> list:
    """Write any WING OSC parameter (sent as text, as the desk displays it).

    Fader and send levels (paths ending /fdr or /lvl) are held to the safety ceiling.
    Returns the value read back.
    """
    if value == "-inf":
        value = "-oo"
    if path.rstrip("/").split("/")[-1] in ("fdr", "lvl") and value != "-oo":
        _level(float(value))
    return _set(path, value)


if __name__ == "__main__":
    mcp.run()
