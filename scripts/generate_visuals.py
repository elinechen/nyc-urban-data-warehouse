"""Generate the two approved P02 portfolio visuals.

Outputs (written to assets/ unless --out-dir is given):
  architecture-overview.svg   technical architecture graphic
  nyc-editorial-cover.svg     editorial cover image
  *.png                       3200 x 2000 renders, only with --png

Inputs are the checked-in evidence files docs/validation.json and
docs/sample_borough_comparison.csv, plus three font files supplied with --fonts-dir.
See docs/visual_assets.md for dependencies, font sources, and licensing.
This script is separate from the warehouse build and does not touch build.py or sql/.
"""
import argparse
import base64
import csv
import hashlib
import html
import io
import json
import math
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# Expected inputs: Google Fonts latin woff2 subsets, pinned by SHA-256.
FONT_FILES = {
    "newsreader-latin.woff2": "01817351be3edfc1714fe6d60ddea6a22a169a5ebd033b50c7f9495e5d9c386a",
    "newsreader-italic-latin.woff2": "a99fb127682b9af538780d21420037452197b0d37dfd273eb108f8a3665d5501",
    "public-sans-latin.woff2": "c1b6da516e0062e9c2f341b3a51dd2d621d946da72f06c6cfe05fd9d2dd8622d",
}
FONT_NOTICE = (
    "Embedded font subsets: Newsreader, Copyright 2020 The Newsreader Project Authors "
    "(https://github.com/productiontype/Newsreader); Public Sans, Copyright 2015 The Public Sans "
    "Project Authors (https://github.com/uswds/public-sans). Licensed under the SIL Open Font "
    "License, Version 1.1 (https://openfontlicense.org). Full texts: assets/FONT-LICENSES.txt."
)
FONTS = None  # set in main()

val = json.loads((ROOT / "docs/validation.json").read_text(encoding="utf-8"))
with (ROOT / "docs/sample_borough_comparison.csv").open(encoding="utf-8", newline="") as fh:
    rows = list(csv.DictReader(fh))
SALES = val["row_counts"]["sales"]
TREES = val["row_counts"]["trees"]

IVORY, PAPER, SKY, COBALT, MIDNIGHT, CHERRY, INK = (
    "#f6f5ef", "#fcfcfa", "#bfd9f2", "#1f4fd1", "#0e1b3d", "#c8102e", "#46506a")
W, H = 1600, 1000


CHECK = []


def n(v):
    return f"{int(v):,}"


def subset(file, chars):
    # OFL 1.1 permits modified versions; these fonts declare no Reserved Font Name.
    from fontTools import subset as ss
    from fontTools.ttLib import TTFont
    font = TTFont(FONTS / file)
    opts = ss.Options()
    opts.flavor = "woff2"
    opts.layout_features = ["*"]
    opts.name_IDs = ["*"]
    opts.notdef_outline = True
    sub = ss.Subsetter(opts)
    sub.populate(text=chars)
    sub.subset(font)
    buf = io.BytesIO()
    font.flavor = "woff2"
    font.recalcTimestamp = False  # keep output byte-for-byte reproducible
    font.save(buf)
    return buf.getvalue()


def font_css(italic, chars):
    def face(fam, file, weight, style="normal"):
        b = base64.b64encode(subset(file, chars)).decode()
        return (f"@font-face{{font-family:'{fam}';font-style:{style};font-weight:{weight};"
                f"src:url(data:font/woff2;base64,{b}) format('woff2');}}")
    return "".join([
        face("Newsreader", "newsreader-latin.woff2", "300 700"),
        face("Newsreader", "newsreader-italic-latin.woff2", "400 600", "italic") if italic else "",
        face("Public Sans", "public-sans-latin.woff2", "100 900"),
    ])


def svg(body, bg, title, desc, italic=False):
    chars = "".join(sorted(set(html.unescape("".join(re.findall(r">([^<]*)</text>", body))))))
    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" role="img" aria-labelledby="t d">
<title id="t">{title}</title>
<desc id="d">{desc}</desc>
<style>/* {FONT_NOTICE} */
{font_css(italic, chars)}
.serif{{font-family:Newsreader,Georgia,serif}}
.sans{{font-family:'Public Sans',Helvetica,Arial,sans-serif}}
.mono{{font-family:ui-monospace,Menlo,Consolas,monospace}}
</style>
<rect width="{W}" height="{H}" fill="{bg}"/>
{body}
</svg>
"""


def text(x, y, s, size, cls="sans", fill=MIDNIGHT, weight=400, anchor="start", extra=""):
    return (f'<text x="{x}" y="{y}" class="{cls}" font-size="{size}" font-weight="{weight}" '
            f'fill="{fill}" text-anchor="{anchor}" {extra}>{s}</text>')


def line(x1, y1, x2, y2, stroke=MIDNIGHT, w=1, extra=""):
    return f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{stroke}" stroke-width="{w}" {extra}/>'


# ---------------------------------------------------------------- Concept A
def concept_a():
    o = []
    # Drafting grid.
    for x in range(40, W, 40):
        o.append(line(x, 0, x, H, "#0e1b3d", 1, 'stroke-opacity="0.035"'))
    for y in range(40, H, 40):
        o.append(line(0, y, W, y, "#0e1b3d", 1, 'stroke-opacity="0.035"'))

    o.append(text(80, 112, "NYC Urban Data Warehouse", 52, "serif", MIDNIGHT, 460))
    o.append(text(82, 150, "Two public NYC datasets, a Python ETL, and a SQLite star schema with a shared borough dimension.",
                  19, "sans", INK))
    o.append(text(1520, 112, "Portfolio extension of a", 16, "sans", INK, 400, "end"))
    o.append(text(1520, 136, "Carnegie Mellon University team project", 16, "sans", INK, 600, "end"))
    o.append(line(80, 186, 1520, 186, MIDNIGHT, 1.5))

    stages = [(80, "1", "Sources"), (470, "2", "Load"), (790, "3", "Warehouse"), (1210, "4", "Analysis")]
    for x, num, label in stages:
        o.append(text(x, 228, num, 15, "serif", COBALT, 600))
        o.append(text(x + 18, 228, label, 15, "sans", MIDNIGHT, 650))

    # Sources.
    def source(y, org, name, code, period, rows_label, color):
        o.append(f'<rect x="80" y="{y}" width="6" height="150" fill="{color}"/>')
        o.append(text(104, y + 20, org, 15, "sans", INK))
        o.append(text(104, y + 50, name, 23, "serif", MIDNIGHT, 560))
        o.append(text(104, y + 76, code, 14, "mono", INK))
        o.append(text(104, y + 118, period, 30, "serif", color, 600))
        o.append(text(104, y + 145, rows_label, 14, "sans", INK))

    source(262, "NYC Department of Finance", "Annualized sales", "w2pb-icbu", "2019–2023",
           f"{n(SALES['source'])} source rows", COBALT)
    source(470, "NYC Parks", "Street Tree Census", "uvpi-gqnh", "2015 vintage",
           f"{n(TREES['source'])} source rows", "#3f6f9e")

    # Load.
    lx = 470
    o.append(f'<rect x="{lx}" y="262" width="250" height="358" fill="{PAPER}" stroke="{MIDNIGHT}" stroke-width="1.5"/>')
    o.append(text(lx + 24, 304, "Python ETL", 26, "serif", MIDNIGHT, 560))
    o.append(text(lx + 24, 330, "build.py", 14, "mono", INK))
    steps = ["Projected CSV snapshots", "SHA-256 and row counts", "Borough, date, key rules",
             "First failing rule logged", "Build fails on schema drift"]
    for i, s in enumerate(steps):
        y = 378 + i * 42
        o.append(line(lx + 24, y - 22, lx + 226, y - 22, MIDNIGHT, 1, 'stroke-opacity="0.15"'))
        o.append(text(lx + 24, y, s, 15, "sans", MIDNIGHT))
    # Flows into load.
    for y in (337, 545):
        o.append(line(410, y, lx, y, MIDNIGHT, 1.2))

    # Warehouse.
    wx, wy, ww, wh = 790, 262, 360, 470
    o.append(f'<rect x="{wx}" y="{wy}" width="{ww}" height="{wh}" fill="none" stroke="{MIDNIGHT}" stroke-width="1.5" stroke-dasharray="2 5"/>')
    o.append(text(wx + 20, wy + 34, "SQLite", 26, "serif", MIDNIGHT, 560))
    o.append(text(wx + 20, wy + 58, "Foreign keys checked, quick_check ok", 14, "sans", INK))

    def table(x, y, w, name, rows_txt, sub, fill, fg):
        o.append(f'<rect x="{x}" y="{y}" width="{w}" height="86" fill="{fill}"/>')
        o.append(text(x + 18, y + 32, name, 16, "mono", fg, 600))
        o.append(text(x + 18, y + 64, rows_txt, 24, "serif", fg, 700))
        o.append(text(x + w - 18, y + 64, sub, 14, "sans", fg, 400, "end"))

    table(wx + 20, 352, 320, "fact_property_sale", n(SALES["accepted"]), "accepted rows", COBALT, "#ffffff")
    table(wx + 70, 476, 220, "dim_borough", "5", "boroughs", MIDNIGHT, "#ffffff")
    table(wx + 20, 600, 320, "fact_street_tree", n(TREES["accepted"]), "census records", SKY, MIDNIGHT)
    for y1, y2 in ((438, 476), (562, 600)):
        o.append(line(wx + 180, y1, wx + 180, y2, MIDNIGHT, 1.5))
    o.append(text(wx + 194, 462, "borough_id", 12, "mono", INK))
    o.append(text(wx + 194, 586, "borough_id", 12, "mono", INK))
    o.append(line(lx + 250, 441, wx - 8, 441, MIDNIGHT, 1.2))

    # Rejected log beneath warehouse.
    o.append(text(wx, 770, "rejected_record", 14, "mono", MIDNIGHT, 600))
    o.append(text(wx, 794, f"{n(SALES['rejected'])} sales rows, all nonpositive price. 0 tree rows.", 14, "sans", INK))

    # Analysis.
    ax = 1210
    def agg(y, name, color):
        o.append(f'<rect x="{ax}" y="{y}" width="310" height="64" fill="{PAPER}" stroke="{color}" stroke-width="1.5"/>')
        o.append(text(ax + 18, y + 28, name, 15, "mono", MIDNIGHT, 600))
        o.append(text(ax + 18, y + 50, "GROUP BY borough_id", 13, "mono", INK))
    agg(352, "sales_by_borough", COBALT)
    agg(600, "trees_by_borough", "#3f6f9e")
    o.append(line(wx + ww - 10, 395, ax - 6, 384, COBALT, 1.2))
    o.append(line(wx + ww - 10, 643, ax - 6, 632, "#3f6f9e", 1.2))
    # Converge.
    o.append(f'<path d="M{ax+155} 416 V470 M{ax+155} 600 V546" stroke="{MIDNIGHT}" stroke-width="1.2" fill="none"/>')
    o.append(f'<rect x="{ax}" y="470" width="310" height="76" fill="{MIDNIGHT}"/>')
    o.append(text(ax + 18, 500, "v_borough_comparison", 15, "mono", "#ffffff", 600))
    o.append(text(ax + 18, 526, "One row per borough, periods kept", 13, "sans", SKY))
    o.append(f'<rect x="{ax}" y="690" width="4" height="58" fill="{CHERRY}"/>')
    o.append(text(ax + 16, 708, "Each fact is aggregated on its own,", 14, "sans", MIDNIGHT, 600))
    o.append(text(ax + 16, 728, "then joined at borough grain.", 14, "sans", MIDNIGHT, 600))
    o.append(text(ax + 16, 748, "No row-level join, no fanout.", 14, "sans", INK))

    # Footer: timeline and figures.
    o.append(line(80, 846, 1520, 846, MIDNIGHT, 1.5))
    tx0, tx1, y0, y1 = 80, 640, 2014, 2025
    def tx(yr):
        return tx0 + (yr - y0) / (y1 - y0) * (tx1 - tx0)
    o.append(text(80, 882, "Observation periods", 14, "sans", MIDNIGHT, 650))
    o.append(line(tx0, 930, tx1, 930, MIDNIGHT, 1, 'stroke-opacity="0.3"'))
    for yr in range(2015, 2025):
        o.append(line(tx(yr), 926, tx(yr), 934, MIDNIGHT, 1, 'stroke-opacity="0.3"'))
        if yr in (2015, 2019, 2024):
            o.append(text(tx(yr), 956, str(yr), 12, "sans", INK, 400, "middle"))
    o.append(f'<rect x="{tx(2015)}" y="912" width="{tx(2016)-tx(2015)}" height="10" fill="#3f6f9e"/>')
    o.append(text(tx(2015), 904, "Trees, 2015", 13, "sans", MIDNIGHT, 600))
    o.append(f'<rect x="{tx(2019)}" y="912" width="{tx(2024)-tx(2019)}" height="10" fill="{COBALT}"/>')
    o.append(text(tx(2019), 904, "Sales, 2019–2023", 13, "sans", MIDNIGHT, 600))

    figs = [(n(SALES["accepted"]), "accepted sales, 2019–2023"),
            (n(TREES["accepted"]), "tree census records, 2015"),
            ("7", "SQL analytical views"), ("9", "passing automated tests")]
    for i, (v, lab) in enumerate(figs):
        x = 740 + i * 200
        o.append(text(x, 918, v, 36, "serif", MIDNIGHT if i > 1 else (COBALT if i == 0 else "#3f6f9e"), 700))
        o.append(text(x, 946, lab, 13, "sans", INK))
    return svg("\n".join(o), IVORY, "NYC Urban Data Warehouse architecture",
               "Two NYC Open Data sources flow through a Python ETL into a SQLite warehouse with two fact tables "
               "and a shared borough dimension; each fact is aggregated separately before a borough-level comparison view.")


# ---------------------------------------------------------------- Concept B
def concept_b():
    o = []
    NIGHT = "#0b1736"
    LIGHT = "#f3f5fa"
    SOFT = "#b8c4dc"
    SALES_C = "#8fb0ff"
    TREE_C = SKY

    o.append(text(90, 104, "NYC Urban Data Warehouse", 18, "sans", SOFT, 600))
    o.append(text(90, 128, "Portfolio extension of a Carnegie Mellon University team project", 15, "sans", SOFT))
    o.append(text(88, 220, "One borough key.", 54, "serif", LIGHT, 460))
    o.append(text(88, 292, "Two eras of city records.", 54, "serif", LIGHT, 460, extra='font-style="italic"'))

    o.append(text(92, 404, n(SALES["accepted"]), 72, "serif", SALES_C, 700))
    o.append(text(94, 436, "accepted property sales", 18, "sans", LIGHT, 600))
    o.append(text(94, 460, "NYC Department of Finance, recorded 2019–2023", 15, "sans", SOFT))
    o.append(text(92, 572, n(TREES["accepted"]), 72, "serif", TREE_C, 700))
    o.append(text(94, 604, "street tree census records", 18, "sans", LIGHT, 600))
    o.append(text(94, 628, "NYC Parks, 2015 census vintage", 15, "sans", SOFT))

    # Skyline: sales towers above the street line, tree canopies below.
    gx0, street = 760, 560
    col = 156
    smax = max(int(r["property_transactions"]) for r in rows)
    tmax = max(int(r["tree_census_records"]) for r in rows)
    o.append(text(gx0, 150, "By borough", 18, "sans", LIGHT, 600))
    o.append(text(gx0, 174, "Above the street: sales, 2019–2023. Below: tree census, 2015. Separate scales.", 15, "sans", SOFT))
    o.append(line(gx0 - 10, street, gx0 + col * 5, street, LIGHT, 1.5))
    for i, r in enumerate(rows):
        cx = gx0 + col * i + col / 2
        s = int(r["property_transactions"])
        t = int(r["tree_census_records"])
        h = s / smax * 300
        CHECK.append(("height", r["borough_name"], s, h))
        bw = 64
        # Tower with lit windows.
        o.append(f'<rect x="{cx-bw/2:.1f}" y="{street-h:.1f}" width="{bw}" height="{h:.1f}" fill="{SALES_C}" fill-opacity="0.9"/>')
        wy = street - h + 10
        while wy < street - 12:
            for k in range(4):
                o.append(f'<rect x="{cx-bw/2+8+k*13:.1f}" y="{wy:.1f}" width="6" height="5" fill="{NIGHT}" fill-opacity="0.35"/>')
            wy += 14
        o.append(text(cx, street - h - 14, n(s), 17, "serif", LIGHT, 700, "middle"))
        # Canopy: circle area proportional to census records.
        rr = math.sqrt(t / tmax) * 62
        CHECK.append(("area", r["borough_name"], t, math.pi * rr * rr))
        o.append(f'<circle cx="{cx:.1f}" cy="{street+18+rr:.1f}" r="{rr:.1f}" fill="{TREE_C}" fill-opacity="0.85"/>')
        o.append(line(cx, street, cx, street + 18, TREE_C, 2))
        o.append(text(cx, street + 18 + 2 * rr + 26, n(t), 17, "serif", LIGHT, 700, "middle"))
        o.append(text(cx, street + 18 + 2 * 62 + 66, r["borough_name"], 15, "sans", LIGHT, 600, "middle"))

    # Pipeline strip.
    py = 880
    o.append(line(90, py - 46, W - 90, py - 46, LIGHT, 1, 'stroke-opacity="0.25"'))
    steps = [("NYC Open Data", "two APIs, SHA-256 verified"), ("Python ETL", "validation and rejection log"),
             ("SQLite", "2 facts, shared dim_borough"), ("Independent aggregation", "one row per borough, no fanout"),
             ("7 SQL views", "9 passing automated tests")]
    for i, (a, b) in enumerate(steps):
        x = 90 + i * 290
        o.append(text(x, py, a, 21, "serif", LIGHT, 560))
        o.append(text(x, py + 26, b, 14, "sans", SOFT))
        if i < len(steps) - 1:
            o.append(line(x + 250, py - 7, x + 274, py - 7, SALES_C, 1.5))
    o.append(text(W - 90, 968, "Historical summaries shown side by side, not a same-period comparison.", 14, "sans", SOFT, 400, "end"))
    return svg("\n".join(o), NIGHT, italic=True, title="NYC Urban Data Warehouse case study", desc=
               "Editorial summary: 293,082 accepted property sales (2019 to 2023) and 683,788 street tree census records (2015), "
               "shown by borough as towers and canopies on separate scales, with the pipeline from NYC Open Data to seven SQL views.")


def check_proportions():
    """Tower height must scale with sales and canopy area with tree records."""
    for kind in ("height", "area"):
        ratios = [v / g for k, _, v, g in CHECK if k == kind]
        if max(ratios) / min(ratios) - 1 > 1e-9:
            sys.exit(f"{kind} is not proportional to its value")


def render_png(svg_path, png_path, chrome):
    subprocess.run([chrome, "--headless=new", "--disable-gpu", "--hide-scrollbars",
                    f"--window-size={W},{H}", "--force-device-scale-factor=2",
                    "--virtual-time-budget=3000", f"--screenshot={png_path}",
                    svg_path.resolve().as_uri()], check=True, capture_output=True)


def main():
    global FONTS
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--fonts-dir", required=True, type=Path, help="folder with the three pinned woff2 files")
    ap.add_argument("--out-dir", type=Path, default=ROOT / "assets")
    ap.add_argument("--png", action="store_true", help="also render 3200 x 2000 PNGs with Chrome")
    ap.add_argument("--chrome", default="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
    args = ap.parse_args()

    for name, digest in FONT_FILES.items():
        path = args.fonts_dir / name
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            sys.exit(f"{path} is missing or does not match the pinned SHA-256")
    FONTS = args.fonts_dir
    if SALES["accepted"] != 293082 or TREES["accepted"] != 683788:
        sys.exit("validation.json counts differ from the approved design; review the copy before regenerating")

    args.out_dir.mkdir(parents=True, exist_ok=True)
    outputs = {"architecture-overview": concept_a(), "nyc-editorial-cover": concept_b()}
    check_proportions()
    for name, content in outputs.items():
        svg_path = args.out_dir / f"{name}.svg"
        svg_path.write_text(content, encoding="utf-8")
        print(svg_path)
        if args.png:
            render_png(svg_path, args.out_dir / f"{name}.png", args.chrome)
            print(args.out_dir / f"{name}.png")


if __name__ == "__main__":
    main()
