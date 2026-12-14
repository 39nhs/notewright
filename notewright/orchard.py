"""Orchard instrument definitions and cache. DSP runs only in the optional skill helpers."""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from . import paths, sfz, wavinfo

# Bump the folder only for a new revision of the synthesis models.
BANK = "orchard-v1"
SCRIPTS = paths.PLUGIN_DIR / "skills" / "compose-song" / "scripts" / "orchard"
GLASS = {"willow-piano": "WillowPiano", "linden-cello": "LindenCello"}
TAGS = {
    "willow-piano": "grand acoustic piano keys", "linden-cello": "bowed cello strings",
    "chamber-strings": "violin violins orchestral ensemble", "solo-viola": "bowed",
    "bass-strings": "contrabass orchestral", "string-pizz": "strings pizzicato",
    "short-strings": "spiccato staccato violin", "round-horn": "french brass",
    "flugelhorn": "brass trumpet", "swell-brass": "horn trombone", "tine-ep": "epiano electric piano",
    "air-choir": "voices vox vocal", "steel-guitar": "acoustic", "nylon-guitar": "acoustic classical",
    "drive-guitar": "distortion electric rock", "clean-guitar": "electric", "cloud-pad": "ambient",
    "velvet-pad": "warm ambient", "celesta": "bell bells", "bubble-pluck": "pluck",
    "silk-lead": "synth saw", "pulse-lead": "synth chip square", "sub-bass": "808 synth",
    "finger-bass": "electric", "studio-kit": "pop rock band", "night-kit": "jazz dark",
    "break-kit": "breakbeat jungle", "circuit-kit": "electronic club", "world-kit": "hand percussion",
}
# Exact generic requests get a musical default instead of an alphabetical tie.
PREFERRED = {
    "808": "trap-808", "808 bass": "trap-808", "808 kick": "boom-808", "drill": "drill-808",
    "slide": "drill-808", "hardstyle": "hardstyle-kick", "phonk": "phonk-808",
    "piano": "willow-piano", "keys": "willow-piano", "strings": "chamber-strings", "violin": "chamber-strings",
    "bass": "finger-bass", "guitar": "clean-guitar", "lead": "silk-lead", "pad": "cloud-pad",
    "warm pad": "velvet-pad", "flute": "air-flute", "drums": "studio-kit", "kit": "studio-kit",
    "drum kit": "studio-kit", "hi hat": "studio-kit", "hihat": "studio-kit", "ride": "studio-kit",
    "crash": "studio-kit", "cymbal": "studio-kit", "cymbals": "studio-kit", "percussion": "world-kit",
    "피아노": "willow-piano", "첼로": "linden-cello", "하이햇": "studio-kit", "하이냇": "studio-kit",
    "크래시": "studio-kit", "크래쉬": "studio-kit", "라이드": "studio-kit", "드럼": "studio-kit",
}


def definitions():
    return json.loads((paths.DATA_DIR / "orchard.json").read_text(encoding="utf-8"))


def _root():
    return paths.home() / "libraries" / BANK


def entries():
    root = _root()
    for slug, row in definitions().items():
        kit = "keymap" in row
        tags = TAGS.get(slug, "").split()
        if "bassPreset" in row:
            tags += ["electronic", "bass", "synth", "sub"]
            if slug == "boom-808":
                tags += ["kick", "long"]
            if slug == "drill-808":
                tags.append("slide")
        if kit:
            tags += ["drums", "percussion"]
            if slug != "world-kit":
                tags += "crash ride hi hat hihat cymbal cymbals".split()
        name = GLASS.get(slug, slug)
        ready = (root / slug / (name + ".sfz")).is_file()
        yield dict(row, id="orchard:" + slug, name=slug.replace("-", " ").title(),
                   status="installed" if ready else "available", kind="drums" if kit else "melodic",
                   tags=tags + [row["ko"]], description=row["ko"] + " · " + row.get("role", slug),
                   license="Generated audio from Notewright Orchard synthesis",
                   credit="Notewright Orchard · synthesized", source="orchard", allLayers=True)


def _command(slug, row, dest):
    common = [sys.executable, "-B"]
    if "bassPreset" in row:
        return common + [str(SCRIPTS / "bass.py"), str(dest), slug]
    if slug in GLASS:
        return common + [str(SCRIPTS / "glasshouse.py"), str(dest), "--only", GLASS[slug]]
    if slug in ("gm-kit", "timpani"):
        return common + [str(SCRIPTS / "extension.py"), str(dest), slug]
    num = str(row["number"])
    return common + [str(SCRIPTS / "build.py"), str(dest), "--start", num, "--end", num, "--workers", "4"]


def _regions(folder, slug, row, validate=False):
    sheet = folder / (GLASS.get(slug, slug) + ".sfz")
    regions = sfz.parse(sheet)
    if not regions:
        raise ValueError(f"{sheet.name}: empty map")
    for region in regions:
        sample = Path(region["sample"])
        if not sample.is_file():
            raise FileNotFoundError(sample)
        if validate:
            wavinfo.info(sample)
    if validate:
        if "keymap" in row:
            keys = set(map(int, row["keymap"]))
            layers = [(1, 127)]
        else:
            keys = set(range(row["low"], row["high"] + 1))
            layers = {"willow-piano": [(1, 68), (69, 93), (94, 127)],
                      "linden-cello": [(1, 72), (73, 127)]}.get(slug, [(1, 79), (80, 127)])
        actual = sorted((key, r["lovel"], r["hivel"]) for r in regions for key in range(r["lo"], r["hi"] + 1))
        if actual != sorted((k, lo, hi) for k in keys for lo, hi in layers):
            raise ValueError(f"{slug}: incomplete key or velocity map")
    return sheet, regions


def materialize(entry, allowed=True):
    """Publish a complete instrument with one directory rename. Two concurrent renders may race safely."""
    slug = entry["id"].split(":", 1)[1]
    row = definitions()[slug]
    folder = _root() / slug
    if not folder.exists():
        if not allowed:
            raise ValueError(f"{entry['id']} is not cached. Run instruments fetch {entry['id']} first")
        folder.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=folder.parent, prefix=".building-") as tmp:
            stage = Path(tmp) / "voice"
            result = subprocess.run(_command(slug, row, stage), capture_output=True, encoding="utf-8", errors="replace",
                                    env=dict(os.environ, PYTHONUTF8="1"))
            if result.returncode:
                detail = result.stderr.strip()[-600:]
                raise ValueError(f"{entry['id']}: local synthesis failed. The optional generator needs NumPy and SciPy "
                                 f"in {sys.executable}. No audio is downloaded. {detail}")
            _regions(stage, slug, row, validate=True)
            try:
                stage.rename(folder)
            except OSError:
                if not folder.is_dir():
                    raise
    sheet, regions = _regions(folder, slug, row)
    attack, release = sfz.envelope(regions)
    return dict(entry, status="installed", path=str(sheet), regions=regions, attack=attack, release=release)


TEMPLATES = {
    "pop": dict(keys="tine-ep", pad="cloud-pad", bass="finger-bass", lead="silk-lead", drums="studio-kit"),
    "ambient": dict(pad="velvet-pad", bells="celesta", voice="air-choir", low="sub-bass"),
    "blues": dict(organ="rock-organ", bass="finger-bass", lead="drive-guitar", drums="night-kit"),
    "bossa": dict(keys="reed-ep", guitar="nylon-guitar", bass="upright-bass", flute="air-flute", drums="night-kit"),
    "folk68": dict(guitar="steel-guitar", drone="pipe-organ", fiddle="solo-viola", bass="upright-bass", drums="world-kit"),
    "mathrock": dict(pad="cloud-pad", bass="pick-bass", pluck="bubble-pluck", lead="clean-guitar", drums="break-kit"),
    "orchestral": dict(violins="chamber-strings", cellos="linden-cello", basses="upright-bass",
                       harp="concert-harp", horn="flugelhorn", flute="air-flute", timpani="timpani"),
}


def template(name, data, heading):
    chosen = TEMPLATES[name]
    if set(chosen) != set(data["instruments"]):
        raise ValueError(f"Update the Orchard assignments for {name}")
    data["instruments"] = {key: "orchard:" + slug for key, slug in chosen.items()}
    return heading + "\n" + json.dumps(data, ensure_ascii=False, indent=2) + "\n"


GM = (
    "willow-piano willow-piano tape-keys willow-piano tine-ep reed-ep clavinet clavinet",
    "celesta celesta music-box vibraphone marimba xylophone celesta dulcimer",
    "drawbar-organ drawbar-organ rock-organ pipe-organ pipe-organ musette harmonica musette",
    "nylon-guitar steel-guitar clean-guitar clean-guitar mute-guitar drive-guitar drive-guitar clean-guitar",
    "upright-bass finger-bass pick-bass fretless-bass slap-bass slap-bass sub-bass reese-bass",
    "chamber-strings solo-viola linden-cello bass-strings tremolo-strings string-pizz concert-harp timpani",
    "chamber-strings chamber-strings cloud-pad velvet-pad air-choir air-choir air-choir brass-stab",
    "flugelhorn swell-brass round-horn flugelhorn round-horn swell-brass analog-brass analog-brass",
    "alto-sax alto-sax tenor-sax tenor-sax oboe oboe bassoon reed-clarinet",
    "piccolo air-flute air-flute bamboo-flute bamboo-flute bamboo-flute piccolo air-flute",
    "pulse-lead silk-lead pulse-lead bubble-pluck drive-guitar air-choir silk-lead reese-bass",
    "cloud-pad velvet-pad cloud-pad air-choir velvet-pad cloud-pad velvet-pad cloud-pad",
    "bubble-pluck cloud-pad celesta velvet-pad music-box bubble-pluck cloud-pad velvet-pad",
    "koto banjo shamisen koto kalimba musette solo-viola oboe",
    "celesta dulcimer steel-pan marimba timpani short-strings bubble-pluck cloud-pad",
    "mute-guitar air-flute cloud-pad piccolo pulse-lead bubble-pluck velvet-pad short-strings",
)


def gm_id(program, drums=False):
    return "orchard:" + ("gm-kit" if drums else GM[program // 8].split()[program % 8])
