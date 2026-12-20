"""One-off: colours + FOH starting processing for the 4-piece band layout."""
import server

COLOURS = {**{c: 9 for c in range(1, 11)}, 11: 3, 12: 3, 13: 7, 14: 7, 15: 14, 16: 14, 17: 14}

# ch: (hpf Hz, pan, [(band, freq, gain, q)], gate thr or None, comp (thr, ratio) or None)
# band: "l"/"h" shelves (freq, gain), 1-4 peaks (freq, gain, q)
PLAN = {
    1:  (40,  0,   [(1, 400, -4, 2), (3, 3500, 3, 1.5)], -35, (-15, 4)),   # Kick In
    2:  (40,  0,   [(1, 400, -4, 2), ("l", 60, 2)],      -35, None),       # Kick Out
    3:  (100, 0,   [(1, 200, 2, 1), (2, 800, -3, 2), ("h", 8000, 2)], None, (-15, 3)),  # Snare Top
    4:  (120, 0,   [(1, 400, -3, 2)],                    None, None),      # Snare Bot
    5:  (250, 30,  [(1, 400, -2, 1.5)],                  None, None),      # Hi-Hat
    6:  (70,  20,  [(1, 400, -4, 2), (3, 4000, 2, 1.5)], -40, None),       # Rack Tom
    7:  (60,  -30, [(1, 400, -4, 2), (3, 4000, 2, 1.5)], -40, None),       # Floor Tom
    8:  (250, -40, [(1, 400, -2, 1.5)],                  None, None),      # Ride
    9:  (150, -100, [(1, 400, -2, 1), ("h", 10000, 2)],  None, None),      # OH L
    10: (150, 100, [(1, 400, -2, 1), ("h", 10000, 2)],   None, None),      # OH R
    11: (40,  0,   [(1, 250, -2, 1.5), (3, 800, 2, 2)],  None, (-15, 4)),  # Bass Mic
    12: (30,  0,   [(1, 250, -2, 1.5), (3, 800, 2, 2)],  None, (-15, 4)),  # Bass DI
    13: (100, -60, [(1, 300, -2, 1.5), (3, 3000, 1, 1.5)], None, None),    # Gtr 1
    14: (100, 60,  [(1, 300, -2, 1.5), (3, 3000, 1, 1.5)], None, None),    # Gtr 2
    15: (100, 0,   [(1, 300, -2, 1.5), (3, 3000, 2, 1.5), ("h", 10000, 1)], None, (-15, 3)),  # Vox 1
    16: (100, -30, [(1, 300, -2, 1.5), (3, 3000, 2, 1.5), ("h", 10000, 1)], None, (-15, 3)),  # Vox 2
    17: (100, 30,  [(1, 300, -2, 1.5), (3, 3000, 2, 1.5), ("h", 10000, 1)], None, (-15, 3)),  # Vox 3
}

problems = []


def put(path, value):
    try:
        server._set(path, value)
    except Exception as e:
        problems.append((path, str(e)))


for ch, col in COLOURS.items():
    put(f"/ch/{ch}/col", col)

for ch in range(25, 41):
    put(f"/ch/{ch}/col", 1)
    put(f"/ch/{ch}/name", "")

for ch, (hpf, pan, eq, gate, comp) in PLAN.items():
    p = f"/ch/{ch}"
    put(f"{p}/flt/lcf", str(hpf))
    put(f"{p}/flt/lc", 1)
    put(f"{p}/pan", str(pan))
    for band in eq:
        if band[0] in ("l", "h"):
            b, f, g = band
            put(f"{p}/eq/{b}f", str(f))
            put(f"{p}/eq/{b}g", str(g))
        else:
            b, f, g, q = band
            put(f"{p}/eq/{b}f", str(f))
            put(f"{p}/eq/{b}g", str(g))
            put(f"{p}/eq/{b}q", str(q))
    put(f"{p}/eq/on", 1)
    if gate is not None:
        put(f"{p}/gate/thr", str(gate))
        put(f"{p}/gate/on", 1)
    if comp is not None:
        put(f"{p}/dyn/thr", str(comp[0]))
        put(f"{p}/dyn/ratio", str(comp[1]))
        put(f"{p}/dyn/on", 1)

# Read back a summary
for ch in PLAN:
    p = f"/ch/{ch}"
    g = server._get
    print(ch, g(f"{p}/name")[0], "| col", g(f"{p}/col")[0],
          "| hpf", g(f"{p}/flt/lcf")[0], "| pan", g(f"{p}/pan")[0],
          "| eq1", g(f"{p}/eq/1f")[0], g(f"{p}/eq/1g")[0],
          "| gate", g(f"{p}/gate/on")[0], "| comp", g(f"{p}/dyn/on")[0],
          "| fdr", g(f"{p}/fdr")[0])
print("swatches cleared:", all(server._get(f"/ch/{c}/name")[0] == "" for c in range(25, 41)))
print("problems:", problems or "none")
