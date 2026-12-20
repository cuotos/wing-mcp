# wingmcp

MCP server for controlling a Behringer WING / WING Compact over the network (OSC, UDP 2223).

## Run

```
claude mcp add wing --scope user -- uv run --script /Users/dan/repos/github/cuotos/wingmcp/server.py
```

Environment variables:

- `WING_IP`: desk IP (default `192.168.1.62`)
- `WING_OSC_PORT`: default `2223`
- `WING_MAX_DB`: safety ceiling for fader and send levels (default `0`)

## Tools

- Read: `get_strip`, `list_channels`, `osc_get`
- Levels: `set_fader`, `set_send`, `set_mute`, `set_main`
- Labels: `set_name`, `set_colour` (1-18; 3 purple, 7 yellow, 9 red, 14 white)
- Processing: `set_pan`, `set_hpf`, `set_eq`, `set_gate`, `set_comp`
- FX: `set_fx` (PLATE, ROOM, ST-DL, ...), `set_insert`
- Raw write: `osc_set`

`foh_start.py` is a one-off script that applied the starting FOH setup for a 4-piece band.

## Notes

- Channels linked to their source (`/ch/N/clink` = 1) show the source's name, colour and icon instead of their own.
- To find the desk, send `WING?` over UDP to port 2222. It replies with its IP, name, model, serial and firmware.
