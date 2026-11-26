"""ESA WorldCover 2021 land cover over Hungary, read from the overviews of its cloud-optimised GeoTIFFs.

Each 3°×3° tile is a 36,000² px COG (DEFLATE, 1024² tiles, uint8) with internal overviews. Only the header and
the tiles of overview OVR (~300 m pixels) are fetched with HTTP range requests, so the full 75 MB files are never
downloaded. Classes are translated to the NLCD codes the world builder already classifies (see TO_NLCD), and the
raster is stored like the old NLCD interim: one string per row, one character per pixel, in lon/lat.
"""

import struct
import zlib

from ..core.source import Source, SourceInfo

BASE = "https://esa-worldcover.s3.eu-central-1.amazonaws.com/v200/2021/map/ESA_WorldCover_10m_2021_v200_{}_Map.tif"
TILES = [f"N{la}E{lo:03d}" for la in (45, 48) for lo in (15, 18, 21)]
OVR = 5  # overview level: 36000 / 2**5 = 1125 px per 3° ≈ 300 m × 200 m at 47° N
HEAD_BYTES = 1 << 16
LON, LAT = (15.9, 23.1), (45.6, 48.7)  # crop window around Hungary
TILE_DEG = 3

# WorldCover class → NLCD code with the same meaning for world.py. WorldCover does not split forest types or
# pasture from cropland; Hungary's forests are mostly broadleaf, so tree cover counts as deciduous (41).
TO_NLCD = {10: 41, 20: 52, 30: 71, 40: 82, 50: 23, 60: 31, 70: 12, 80: 11, 90: 95, 95: 90, 100: 71, 0: 0}
LEGEND = {0: ".", 11: "w", 12: "i", 23: "m", 31: "b", 41: "d", 52: "s", 71: "g", 82: "c", 90: "f", 95: "v"}


def _ifds(head: bytes):
    """Yield (width, height, tile_w, tile_h, compression, offsets_ref, counts_ref) for each IFD in the header."""
    if head[:4] != b"II*\x00":
        raise ValueError("not a little-endian classic TIFF")
    off = struct.unpack_from("<I", head, 4)[0]
    while off:
        n = struct.unpack_from("<H", head, off)[0]
        tags = {}
        for k in range(n):
            tag, typ, cnt, val = struct.unpack_from("<HHII", head, off + 2 + 12 * k)
            tags[tag] = (typ, cnt, val if typ == 4 or cnt > 1 else val & 0xFFFF)
        yield tags
        off = struct.unpack_from("<I", head, off + 2 + 12 * n)[0]


def _array(head: bytes, ref) -> list[int]:
    typ, cnt, val = ref
    if cnt == 1:
        return [val]
    fmt = {3: "H", 4: "I", 16: "Q"}[typ]
    if val + cnt * struct.calcsize(fmt) > len(head):
        raise ValueError("tile index lies beyond the fetched header")
    return list(struct.unpack_from(f"<{cnt}{fmt}", head, val))


def _overview_layout(head: bytes):
    tags = list(_ifds(head))[OVR]
    w, h, tw, th = tags[256][2], tags[257][2], tags[322][2], tags[323][2]
    if tags[259][2] != 8 or tags[258][2] != 8:
        raise ValueError("expected DEFLATE-compressed 8-bit tiles")
    return w, h, tw, th, _array(head, tags[324]), _array(head, tags[325])


class WorldCover(Source):
    info = SourceInfo(
        id="worldcover",
        title="ESA WorldCover 2021 (10 m land cover, v200)",
        publisher="European Space Agency (ESA WorldCover consortium)",
        homepage="https://esa-worldcover.org/",
        license="CC BY 4.0. © ESA WorldCover project 2021 / Contains modified Copernicus Sentinel data (2021)",
        description="Global 10 m land cover from Sentinel-1 and -2, read from the files' built-in ~300 m overview. "
        "Each hex's biome (forest, cropland, grassland, wetland, urban...) and its land-cover shares come from about "
        "400 points sampled inside it. WorldCover has no pasture class and does not split forest types.",
        used_for=["Hex land cover (biomes)", "Forest / cropland / built-up shares"],
    )

    def fetch(self, force=False):
        for t in TILES:
            url = BASE.format(t)
            head = self.download(url, f"{t}_head.bin", force=force, headers={"Range": f"bytes=0-{HEAD_BYTES - 1}"}).read_bytes()
            *_, offs, cnts = _overview_layout(head)
            lo, hi = min(offs), max(o + c for o, c in zip(offs, cnts))
            self.download(url, f"{t}_ovr{OVR}.bin", force=force, headers={"Range": f"bytes={lo}-{hi - 1}"})

    def process(self):
        # Output raster on the overview's pixel size, cropped to the window.
        step = TILE_DEG / (36000 >> OVR)
        cols = round((LON[1] - LON[0]) / step)
        nrows = round((LAT[1] - LAT[0]) / step)
        grid = [bytearray(cols) for _ in range(nrows)]  # NLCD codes, 0 = no data
        lut = bytes(TO_NLCD.get(v, 0) for v in range(256))
        for t in TILES:
            head = (self.raw_dir / f"{t}_head.bin").read_bytes()
            body = (self.raw_dir / f"{t}_ovr{OVR}.bin").read_bytes()
            w, h, tw, th, offs, cnts = _overview_layout(head)
            base = min(offs)
            lat_top, lon_left = int(t[1:3]) + TILE_DEG, int(t[4:7])
            across = -(-w // tw)
            for k, (o, c) in enumerate(zip(offs, cnts)):
                if not c:
                    continue
                px = zlib.decompress(body[o - base : o - base + c]).translate(lut)
                ty, tx = divmod(k, across)
                for r in range(th):
                    y = ty * th + r
                    if y >= h:
                        break
                    out_r = round((LAT[1] - (lat_top - (y + 0.5) * step)) / step - 0.5)
                    if not 0 <= out_r < nrows:
                        continue
                    x0 = tx * tw
                    c0 = round((lon_left + (x0 + 0.5) * step - LON[0]) / step - 0.5)
                    n = min(tw, w - x0)
                    a, b = max(0, -c0), min(n, cols - c0)
                    if a < b:
                        grid[out_r][c0 + a : c0 + b] = px[r * tw + a : r * tw + b]
        codes = {v: k for k, v in LEGEND.items()}
        table = bytes(ord(LEGEND.get(v, ".")) for v in range(256))
        return {
            "vintage": "ESA WorldCover 2021 v200",
            "_files": [f"{t}_{s}" for t in TILES for s in ("head.bin", f"ovr{OVR}.bin")],
            "crs": "EPSG:4326",
            "x0": LON[0] + step / 2, "dx": step, "y0": LAT[1] - step / 2, "dy": -step, "cols": cols,
            "legend": codes,
            "rows": [row.translate(table).decode("ascii") for row in grid],
        }
