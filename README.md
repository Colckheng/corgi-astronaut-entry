# corgi-astronaut-entry

[![make.fun · u-anhtan7d123-corgi-astronaut-slurping-ramen-in-zero-f73bc4e8](https://make.fun/badge/u-anhtan7d123-corgi-astronaut-slurping-ramen-in-zero-f73bc4e8.svg)](https://make.fun/bounty/u-anhtan7d123-corgi-astronaut-slurping-ramen-in-zero-f73bc4e8?utm_source=github&utm_medium=readme&utm_campaign=u-anhtan7d123-corgi-astronaut-slurping-ramen-in-zero-f73bc4e8)
[![rank](https://make.fun/badge/u-anhtan7d123-corgi-astronaut-slurping-ramen-in-zero-f73bc4e8/Colckheng/corgi-astronaut-entry/rank.svg)](https://make.fun/bounty/u-anhtan7d123-corgi-astronaut-slurping-ramen-in-zero-f73bc4e8/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-anhtan7d123-corgi-astronaut-slurping-ramen-in-zero-f73bc4e8)
[![reward](https://make.fun/badge/u-anhtan7d123-corgi-astronaut-slurping-ramen-in-zero-f73bc4e8/Colckheng/corgi-astronaut-entry/reward.svg)](https://make.fun/bounty/u-anhtan7d123-corgi-astronaut-slurping-ramen-in-zero-f73bc4e8?utm_source=github&utm_medium=readme&utm_campaign=u-anhtan7d123-corgi-astronaut-slurping-ramen-in-zero-f73bc4e8)

![Corgi astronaut slurping ramen in zero gravity](docs/entry.png)

A single-file, dependency-free Python entry that paints a cheerful illustrated poster: a chubby orange-and-white corgi in a tiny white spacesuit, sealed in a bubble helmet, floating weightless inside a cozy spaceship cabin while slurping a bundle of instant ramen straight out of a red takeaway cup with a pair of wooden chopsticks.

## The picture

- **Hero:** a big, smiling corgi (about 300 px wide at the final 1024 px size) with upright pointed ears and pink inner ears, round fluffy cheeks, a white muzzle blaze, a shiny black nose, happy closed-arc eyes, pink blush and an open laughing mouth with tongue. Its short stubby legs are splayed out, one paw paddles the air, the other grips the chopsticks.
- **Spacesuit:** rounded white torso, chest control panel with coloured buttons and a tiny heart monitor, shoulder mission patch, red-orange cuffs on sleeves and legs, a life-support backpack with vent slots and a red-tipped antenna, plus a loose orange tether strap with a metal clip drifting beside its belly.
- **Ramens:** a tilted red instant-ramen cup with a cream label band and a paw-print logo, heaped with golden noodles, narutomaki, spring onion rings and corn. Three wiggly strands connect the heap to the chopsticks, one thick strand is being slurped into the mouth, and loose strands, steam curls, broth droplets, a halved egg and a narutomaki slice drift away in the weightlessness.
- **Window & Earth:** a large bolted porthole on the upper left with a metallic rim, bolted bolts, highlight arcs, glass reflections and a dark starfield. Inside it hangs a big Earth: deep-blue oceans with a sunlit glow, rounded green continents with tan deserts, a spiral of white clouds and wispy bands, a polar ice cap, a blue atmosphere halo, a bright sunlit limb and a shaded night-side terminator.
- **Zero-gravity comedy props:** an upside-down potted succulent, a floating fish-shaped sauce packet, a drifting spoon, half an egg, narutomaki, onion rings, droplets, tiny hearts and sparkles, plus a star mission-patch sticker on the wall.
- **Cabin:** deep teal/navy vertical gradient wall with panel seams, rivets, a rounded wall panel and a warm ceiling light that casts a soft amber glow from the upper right.

No lettering is used anywhere; the story is carried purely by shapes and colour.

## How it works (pure standard library rasterizer)

`main.py` uses nothing but `os`, `sys`, `math`, `struct`, `zlib` and `time`. No Pillow, no numpy, no network, no third-party code.

- **Canvas:** three planar `bytearray` planes (R, G, B) for a supersampled 2048×2048 canvas; all drawing coordinates are expressed in a 1024 px design space and multiplied by `SS = 2`.
- **Span fills:** every primitive resolves to horizontal spans drawn as `bytearray` slice assignments (`plane[o:o+n] = _PX[rgb] * n`) for opaque fills, and per-channel `bytes.translate` lookup tables for alpha blending, so inner loops run in C.
- **Primitives:** rotated ellipses/circles (with optional analytic circle clip for the porthole), even-odd scanline polygons, rounded rectangles, variable-join ribbon polygons for translucent strokes, circle-stamped thick strokes, arcs/rings, spiral ribbons, quadratic/cubic Bézier polylines, wavy strands, quantised radial glows and vertical gradients.
- **Downsampling:** each 2× plane is box-filtered to 1024×1024, giving clean anti-aliased edges.
- **PNG encoder:** a tiny hand-written encoder emits a valid 24-bit RGB PNG (signature, `IHDR`, one zlib-compressed `IDAT` of filter-0 scanlines, `IEND`) with CRC32 chunks via `zlib.crc32` and `struct`.
- **Output rule:** writes `entry.png` into `$MAKEFUN_OUTPUT_DIR` if set, otherwise `/output`; the directory is created with `os.makedirs(..., exist_ok=True)`.
- **Speed:** the whole render and encode finishes in roughly one to one and a half seconds in CPython.

## Run

```bash
# default output path ( /output/entry.png )
python main.py

# local run
set MAKEFUN_OUTPUT_DIR=out
python main.py
```

Output: a 1024×1024 PNG at `out/entry.png`, about 170 KB (well under the 1 MiB limit).
