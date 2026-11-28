#!/usr/bin/env python3
"""
Builds a self-contained bundle of Sphagn-ordle games for the Discord bot, so the bot never needs your image library.

    python make_games.py                         # 400 games from the folder in config.json
    python make_games.py --count 200 --zip       # fewer games, and also write discord_games.zip

Each game = one species + up to 7 images (Plant Live, Branch, Branch Leaf, Branch Cortex, Branch Leaf Section,
Stem Leaf, Stem Cortex). Favourites (from atlas.db) are preferred for each image, otherwise a random matching image
is used. Images are resized, saved as JPEG and stripped of all metadata (no GPS / camera info).
Images from the folders in --exclude (default: calphotos, Herbarium_Accessions) are never used.
Images from folders whose name says the ID is uncertain ("most likely", "?", "cf" ...) are skipped.
"""
import argparse
import json
import os
import random
import sqlite3
import sys
import time
import zipfile
from collections import defaultdict
from hashlib import sha1
from pathlib import Path

try:
    from PIL import Image, ImageOps
    Image.MAX_IMAGE_PIXELS = None
except ImportError:
    sys.exit("Pillow is required:  pip install pillow")

from wordle_core import STAGES, STAGE_LABELS, Taxonomy, parse_species

APP_DIR = Path(__file__).resolve().parent
IMG_EXT = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".tif", ".tiff"}


def favourites(db_path):
    if not Path(db_path).exists():
        return set()
    con = sqlite3.connect(str(db_path))
    try:
        return {r[0] for r in con.execute("SELECT rel FROM meta WHERE favorite=1")}
    except sqlite3.Error:
        return set()
    finally:
        con.close()


def scan(root, exclude, tax):
    """species -> stage index -> [(rel, size, mtime)]"""
    root_name = root.name
    by_species = defaultdict(lambda: defaultdict(list))
    skipped = defaultdict(int)
    for dirpath, dirnames, filenames in os.walk(root):
        rel_dir = Path(dirpath).relative_to(root).as_posix()
        top = rel_dir.split("/")[0] if rel_dir != "." else ""
        if top.lower() == "thumbnails" or top.lower() in exclude:
            dirnames[:] = []
            continue
        for fn in filenames:
            stem, ext = os.path.splitext(fn)
            if ext.lower() not in IMG_EXT:
                continue
            k = next((i for i, (_l, rx) in enumerate(STAGES) if rx.search(stem)), None)
            if k is None:
                continue
            rel = fn if rel_dir == "." else rel_dir + "/" + fn
            hit = parse_species(root_name + "/" + rel, tax)
            if not hit:
                skipped["no species in folder name"] += 1
                continue
            species, uncertain = hit
            if uncertain:
                skipped["uncertain ID"] += 1
                continue
            st = (Path(dirpath) / fn).stat()
            by_species[species][k].append((rel, st.st_size, int(st.st_mtime * 1000)))
    return by_species, skipped


def build(args):
    cfg = {}
    try:
        cfg = json.loads((APP_DIR / "config.json").read_text(encoding="utf-8"))
    except Exception:
        pass
    folder = args.photos or cfg.get("photo_folder")
    if not folder or not Path(folder).is_dir():
        sys.exit("Photo folder not found. Pass --photos PATH or run app.py once so config.json exists.")
    root = Path(folder)
    exclude = {e.lower() for e in args.exclude}
    tax = Taxonomy.from_index_html(APP_DIR / "index.html")
    favs = favourites(args.db or APP_DIR / "atlas.db")
    rnd = random.Random(args.seed)

    print(f"Photo folder: {root}\nExcluding   : {', '.join(sorted(exclude)) or '(nothing)'}")
    by_species, skipped = scan(root, exclude, tax)
    eligible = [sp for sp, st in by_species.items() if len(st) >= args.min_stages]
    print(f"{len(by_species)} species have matching images; {len(eligible)} have at least {args.min_stages} of the 7 views.")
    for why, n in skipped.items():
        print(f"  skipped {n} images: {why}")
    if not eligible:
        sys.exit("Nothing to build. (Check folder names like 'S capillifolium' and file names like 'Branch Leaf 1'.)")

    use = defaultdict(int)                                     # how often each image has been used (for variety)
    ngames = defaultdict(int)
    made, seen = [], defaultdict(set)
    rnd.shuffle(eligible)
    pool = list(eligible)
    while len(made) < args.count and pool:
        progressed = False
        for sp in list(pool):
            if len(made) >= args.count:
                break
            stages = by_species[sp]
            chosen = []
            for k in sorted(stages):
                cands = stages[k]
                # a species' first game prefers your favourites; later games draw on every matching image
                # (least-used first) so 400 games do not all look the same
                pref = ([c for c in cands if c[0] in favs] or cands) if not ngames[sp] else cands
                low = min(use[c[0]] for c in pref)
                chosen.append((k, rnd.choice([c for c in pref if use[c[0]] == low])))
            key = tuple(c[1][0] for c in chosen)
            if key in seen[sp]:                                              # try a different mix once, else retire
                chosen = [(k, rnd.choice(stages[k])) for k in sorted(stages)]
                key = tuple(c[1][0] for c in chosen)
                if key in seen[sp]:
                    pool.remove(sp)
                    continue
            seen[sp].add(key)
            for _k, c in chosen:
                use[c[0]] += 1
            made.append((sp, chosen))
            ngames[sp] += 1
            progressed = True
        if not progressed:
            break
    rnd.shuffle(made)

    out = Path(args.out)
    (out / "images").mkdir(parents=True, exist_ok=True)
    games, done = [], {}
    t0 = time.time()
    for gid, (sp, chosen) in enumerate(made, 1):
        imgs = []
        for k, (rel, size, mt) in chosen:
            name = sha1(f"{rel}|{size}|{mt}|{args.size}".encode()).hexdigest()[:16] + ".jpg"
            if name not in done:
                dst = out / "images" / name
                if not dst.exists():
                    with Image.open(root / rel) as im:
                        im = ImageOps.exif_transpose(im)
                        if im.mode not in ("RGB", "L"):
                            im = im.convert("RGB")
                        im.thumbnail((args.size, args.size), Image.LANCZOS)
                        im.save(dst, "JPEG", quality=args.quality, optimize=True)       # no exif/icc passed -> metadata stripped
                done[name] = True
            imgs.append({"label": STAGE_LABELS[k], "file": name})
        games.append({"id": gid, "species": sp, "section": tax.section(sp), "images": imgs})
        if gid % 50 == 0:
            print(f"  {gid}/{len(made)} games ...")

    all_species = {n: sec for n, sec in tax.section_of.items()}
    for g in games:
        all_species.setdefault(g["species"], tax.section(g["species"]))
    bundle = {"version": 1, "created": time.strftime("%Y-%m-%dT%H:%M:%S"), "max_guesses": len(STAGES),
              "species": all_species, "synonyms": tax.syn, "games": games}
    (out / "games.json").write_text(json.dumps(bundle, ensure_ascii=False), encoding="utf-8")

    used = {g["species"] for g in games}
    size_mb = sum(f.stat().st_size for f in (out / "images").iterdir()) / 1e6
    print(f"\nDone in {time.time()-t0:.0f}s: {len(games)} games, {len(used)} species, {len(done)} unique images, {size_mb:.0f} MB -> {out}")
    if len(games) < args.count:
        print(f"(Only {len(games)} unique games were possible with the images available.)")
    if args.zip:
        zp = Path(str(out).rstrip("/\\") + ".zip")
        with zipfile.ZipFile(zp, "w", zipfile.ZIP_STORED) as z:
            z.write(out / "games.json", "games.json")
            for f in sorted((out / "images").iterdir()):
                z.write(f, "images/" + f.name)
        print(f"Wrote {zp}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Build Sphagn-ordle games for the Discord bot")
    ap.add_argument("--photos", help="photo folder (default: from config.json)")
    ap.add_argument("--db", help="atlas.db with your favourites (default: next to this script)")
    ap.add_argument("--out", default=str(APP_DIR / "discord_games"))
    ap.add_argument("--count", type=int, default=400)
    ap.add_argument("--exclude", nargs="*", default=["calphotos", "Herbarium_Accessions"],
                    help="top-level folders to leave out entirely")
    ap.add_argument("--min-stages", type=int, default=3, help="species need at least this many of the 7 views")
    ap.add_argument("--size", type=int, default=1400, help="longest edge in pixels")
    ap.add_argument("--quality", type=int, default=82)
    ap.add_argument("--seed", type=int)
    ap.add_argument("--zip", action="store_true")
    build(ap.parse_args())
