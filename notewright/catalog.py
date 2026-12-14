"""Instrument catalog: built-in synth voices, downloadable libraries (data/registry.json, e.g. VSCO 2 CE) and instruments
scanned from folders on this computer (SFZ files, note-named WAV sets, drum one-shots, a graze Instruments~ library).

An instrument entry is a list of sample regions: {sample, lo, hi, key (root), lovel, hivel, volume dB, seq}. The engine plays
one sample per part, so a song uses only the regions its notes need (see choose_regions)."""
import hashlib
import http.client
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

from . import additive, orchard, paths, sfz, synthkit, wavinfo
from .notes import DRUMS, NOTE_RE, note_number

VELOCITY_WORDS = {"ppp": 16, "pp": 33, "p": 49, "mp": 64, "mf": 80, "f": 96, "ff": 112, "fff": 127}
SYNONYMS = {"piano": ["keys", "upright"], "violin": ["strings"], "strings": ["violin", "viola", "cello", "pad"],
            "drums": ["kit", "percussion"], "kit": ["drums"], "bass": ["sub", "contrabass"], "pad": ["strings", "ambient"],
            "lead": ["synth"], "bell": ["mallet", "glockenspiel", "chimes"], "orchestra": ["orchestral"], "orchestral": ["strings", "brass"],
            "horn": ["french horn", "brass"], "guitar": ["pluck", "plucked"], "short": ["staccato", "pizzicato"], "long": ["sustained"],
            "soft": ["quiet"], "808": ["sub", "bass"], "electronic": ["synth"], "acoustic": ["orchestral"]}


class CatalogError(RuntimeError):
    pass


def _catalog_path():
    return paths.home() / "catalog.json"


def load():
    path = _catalog_path()
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return {"version": 1, "instruments": {}}


def save(catalog):
    _catalog_path().write_text(json.dumps(catalog, indent=1, ensure_ascii=False), encoding="utf-8")


def registry():
    return json.loads((paths.DATA_DIR / "registry.json").read_text(encoding="utf-8"))


def all_entries():
    """Every known instrument: installed (built-in + catalog) and downloadable (status 'available')."""
    entries = {e["id"]: dict(e, status="installed") for e in synthkit.entries()}
    for e in load()["instruments"].values():
        entries[e["id"]] = dict(e, status="installed")
    for e in registry()["instruments"]:
        if e["id"] not in entries:
            entries[e["id"]] = dict(e, status="available", source=e["library"])
    entries.update((e["id"], e) for e in orchard.entries())
    return entries


def get(instrument_id):
    entry = all_entries().get(instrument_id)
    if not entry:
        raise CatalogError(f"unknown instrument '{instrument_id}' (see: instruments list / find)")
    if entry["source"] == "orchard" and entry["status"] == "installed":
        return orchard.materialize(entry, allowed=False)
    return entry


# ---------- search ----------

def _words(text):
    return [w for w in re.split(r"[^a-z0-9#]+", text.lower()) if w]


def find(query, kind=None, limit=8):
    """Ranks instruments by how many query words (and synonyms) match id, name, tags and description. Prefer the new palette for common roles."""
    wanted = _words(query)
    preferred = orchard.PREFERRED.get(" ".join(wanted) or query.strip())
    expanded = set(wanted)
    for w in wanted:
        expanded.update(x for s in SYNONYMS.get(w, []) for x in _words(s))
    results = []
    for e in all_entries().values():
        if kind and e.get("kind") != kind:
            continue
        hay = set(_words(" ".join([e["id"], e.get("name", ""), e.get("description", "")] + e.get("tags", []))))
        direct = sum(1 for w in wanted if w in hay)
        related = sum(1 for w in expanded - set(wanted) if w in hay)
        original = e["id"].startswith("orchard:")
        priority = preferred and e["id"] == "orchard:" + preferred
        if direct or related or priority or (original and query.strip() and query.strip() in e["ko"]):
            bonus = 12 if priority else 1 if original and (direct or not wanted) else 0
            results.append((direct * 3 + related + bonus + (0.5 if e["status"] == "installed" else 0), e))
    results.sort(key=lambda x: (-x[0], x[1]["id"]))
    return [dict(e, score=round(score, 1)) for score, e in results[:limit]]


# ---------- downloads ----------

def _download(url, target: Path):
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_suffix(target.suffix + ".part")
    with urllib.request.urlopen(url, timeout=120) as response, open(temp, "wb") as out:
        shutil.copyfileobj(response, out)
    temp.replace(target)


_https_blocked = set()          # libraries whose https host failed in this run: go straight to git


def _git(*args, timeout=600):
    git = shutil.which("git")
    if not git:
        raise CatalogError("git is not installed")
    result = subprocess.run([git, "-c", "core.autocrlf=false", "--literal-pathspecs", *args], capture_output=True, text=True,
                            timeout=timeout)
    if result.returncode != 0:
        raise CatalogError(f"git {args[0] if args[0] != '-C' else args[2]} failed: {(result.stderr or result.stdout).strip()[-800:]}")
    return result.stdout


def _git_checkout(library_id, library, folder: Path, relatives):
    """Downloads files of a pinned library commit over git (github.com) instead of https (raw.githubusercontent.com), for
    networks that allow only the first, such as claude.ai's sandbox. A blobless partial clone fetches only the files asked for."""
    if not library.get("git") or not library.get("commit"):
        raise CatalogError(f"{library_id}: https download failed and the library has no git source")
    (paths.home() / "git").mkdir(exist_ok=True)       # temporary repo: the files end up in the library folder, not twice on disk
    repo = Path(tempfile.mkdtemp(prefix=library_id + "-", dir=paths.home() / "git"))
    try:
        _git("init", "-q", str(repo))
        _git("-C", str(repo), "remote", "add", "origin", library["git"])
        _git("-C", str(repo), "fetch", "-q", "--depth", "1", "--filter=blob:none", "origin", library["commit"])
        folder.mkdir(parents=True, exist_ok=True)
        for i in range(0, len(relatives), 100):      # keeps the command line short on Windows
            _git("-C", str(repo), f"--work-tree={folder}", "checkout", library["commit"], "--", *relatives[i:i + 100])
    finally:
        shutil.rmtree(repo, onerror=_make_writable_and_retry)


def _make_writable_and_retry(function, path, _):
    """git marks its pack files read-only, which stops rmtree on Windows."""
    try:
        os.chmod(path, 0o700)
        function(path)
    except OSError:
        pass


def _get_files(library_id, folder: Path, relatives, label="", quiet=False):
    """Makes sure the library files (paths relative to its folder) exist locally: https first, then git."""
    library = registry()["libraries"][library_id]
    missing = [r for r in relatives if not (folder / r).exists()]
    if not missing:
        return
    if os.environ.get("NOTEWRIGHT_DOWNLOAD") != "git" and library_id not in _https_blocked:
        try:
            for i, relative in enumerate(missing):
                if not quiet and label:
                    print(f"  {label}: {i + 1}/{len(missing)} {relative}", file=sys.stderr)
                _download(library["raw"] + urllib.parse.quote(relative), folder / relative)
            return
        except (OSError, http.client.HTTPException) as error:
            _https_blocked.add(library_id)
            if not quiet:
                print(f"  https download failed ({error}); trying git from {library.get('git') or 'nowhere'}", file=sys.stderr)
            missing = [r for r in missing if not (folder / r).exists()]
    if not quiet and label:
        print(f"  {label}: {len(missing)} file(s) over git", file=sys.stderr)
    try:
        _git_checkout(library_id, library, folder, missing)
    except (CatalogError, OSError, subprocess.SubprocessError) as error:
        raise CatalogError(f"could not download {library_id} files ({error}). Allow access to raw.githubusercontent.com, or to "
                           "github.com with git installed; built-in synths and your own instruments work offline.") from error


def downloads():
    """How registry libraries can be downloaded here: "https", "git" (github.com only) or None."""
    reg = registry()
    library_id, library = next(iter(reg["libraries"].items()))
    if os.environ.get("NOTEWRIGHT_DOWNLOAD") != "git":
        probe = next(e["sfz"] for e in reg["instruments"] if e["library"] == library_id)
        try:
            with urllib.request.urlopen(library["raw"] + urllib.parse.quote(probe), timeout=10) as response:
                response.read(1)
            return "https"
        except (OSError, http.client.HTTPException):
            pass
    try:
        _git("ls-remote", "-q", library["git"], "HEAD", timeout=30)
        return "git"
    except (CatalogError, KeyError, OSError, subprocess.SubprocessError):
        return None


def _layer(regions, velocity):
    """Keeps one velocity layer and the first round robin per key zone."""
    zones = {}
    for r in regions:
        zones.setdefault((r["lo"], r["hi"]), []).append(r)
    chosen = []
    for zone in zones.values():
        first = [r for r in zone if r.get("seq", 1) == 1] or zone
        covering = [r for r in first if r["lovel"] <= velocity <= r["hivel"]] or first
        chosen.append(min(covering, key=lambda r: abs((r["lovel"] + r["hivel"]) / 2 - velocity)))
    return chosen


def _safe_members(names, target):
    root = target.resolve()
    for name in names:
        where = (root / name).resolve()
        if where != root and root not in where.parents:
            raise CatalogError(f"archive member '{name}' would land outside {root}: not unpacked")


def _seven_zip(archive, target):
    exe = next((shutil.which(x) for x in ("7z", "7zz", "7za") if shutil.which(x)), None)
    if exe:
        result = subprocess.run([exe, "x", "-y", f"-o{target}", str(archive)], capture_output=True, text=True, encoding="utf-8",
                                errors="replace")
        if result.returncode != 0:
            raise CatalogError(f"7-Zip could not unpack {archive.name}: {(result.stderr or result.stdout).strip()[-500:]}")
        return
    try:
        import py7zr
    except ImportError:
        raise CatalogError(f"{archive.name} is a .7z archive: install 7-Zip (7z on the PATH) or `pip install py7zr`, then fetch "
                           "again") from None
    with py7zr.SevenZipFile(archive) as z:
        _safe_members(z.getnames(), target)
        z.extractall(target)


def _unpack(archive, target):
    """Unpacks a .zip, .tar(.gz/.bz2/.xz) or .7z archive into target, refusing members that point outside it."""
    name = archive.name.lower()
    target.mkdir(parents=True, exist_ok=True)
    if name.endswith(".zip"):
        with zipfile.ZipFile(archive) as z:
            _safe_members(z.namelist(), target)
            z.extractall(target)
    elif re.search(r"\.(tar(\.(gz|bz2|xz))?|tgz|tbz2|txz)$", name):
        with tarfile.open(archive) as t:
            members = [m for m in t.getmembers() if m.isfile() or m.isdir()]      # no links or devices
            _safe_members([m.name for m in members], target)
            t.extractall(target, members=members)
    elif name.endswith(".7z"):
        _seven_zip(archive, target)
    else:
        raise CatalogError(f"{archive.name}: unknown archive type (zip, tar.gz, tar.bz2, tar.xz, 7z)")


def _sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _get_archive(library_id, library, quiet=False):
    """A library shipped as one archive ("archive": {"url", "sha256", "size"}): downloaded once, checked, unpacked into the library
    folder; the archive itself is deleted after unpacking. Returns the folder."""
    spec = library["archive"]
    folder = paths.home() / "libraries" / library_id
    marker = folder / ".notewright-archive"
    if marker.exists() and marker.read_text(encoding="utf-8").strip() == spec["sha256"]:
        return folder
    downloads = paths.home() / "downloads" / library_id
    downloads.mkdir(parents=True, exist_ok=True)
    archive = downloads / urllib.parse.unquote(spec["url"].rsplit("/", 1)[-1])
    if not archive.exists() or archive.stat().st_size != spec.get("size", archive.stat().st_size):
        if not quiet:
            print(f"  {library_id}: downloading {spec.get('size', 0) / 1e6:.0f} MB once from {urllib.parse.urlsplit(spec['url']).netloc}"
                  + (" (unpacks to more; it can take a while)" if spec.get("size", 0) > 100e6 else ""), file=sys.stderr)
        try:
            _download(spec["url"], archive)
        except (OSError, http.client.HTTPException) as error:
            raise CatalogError(f"could not download {library_id} from {spec['url']} ({error}). Download it yourself, put the file in "
                               f"{downloads} and fetch again, or `instruments scan` the unpacked folder.") from error
    found = _sha256(archive)
    if found != spec["sha256"]:
        archive.unlink()
        raise CatalogError(f"{library_id}: the download's SHA-256 is {found}, not the pinned {spec['sha256']}: deleted it, not used")
    partial = folder.with_name(library_id + ".partial")
    shutil.rmtree(partial, ignore_errors=True)
    _unpack(archive, partial)
    shutil.rmtree(folder, ignore_errors=True)
    partial.replace(folder)
    marker.write_text(spec["sha256"] + "\n", encoding="utf-8")
    archive.unlink()
    return folder


def _archive_sfz(folder, pattern, instrument_id):
    """The SFZ an archive library entry names: a path, or a glob (the shortest match wins)."""
    if "*" not in pattern:
        return folder / pattern
    matches = sorted(folder.glob(pattern), key=lambda p: (len(p.parts), len(p.name), str(p)))
    if not matches:
        raise CatalogError(f"{instrument_id}: no SFZ matching '{pattern}' in {folder}")
    return matches[0]


def fetch(instrument_id, velocity=100, all_layers=False, quiet=False, refresh=False):
    """Downloads a registry instrument (its SFZ map and only the samples it needs, or the library's archive once) and installs it in
    the catalog."""
    entry = get(instrument_id)
    if entry["source"] == "orchard":
        return orchard.materialize(entry) if entry["status"] != "installed" else entry
    if entry["status"] == "installed" and not refresh:
        return entry
    if refresh:
        entry = next(dict(e, status="available", source=e["library"]) for e in registry()["instruments"] if e["id"] == instrument_id)
    library = registry()["libraries"][entry["library"]]
    if library.get("archive"):
        folder = _get_archive(entry["library"], library, quiet=quiet)
        sfz_path = _archive_sfz(folder, entry["sfz"], instrument_id)
        regions = sfz.parse(sfz_path)
        missing = [r for r in regions if not Path(r["sample"]).exists()]
        if missing:
            regions, _ = _relocate(regions, sfz_path, missing)
            if any(not Path(r["sample"]).exists() for r in regions):
                raise CatalogError(f"{instrument_id}: {sum(1 for r in regions if not Path(r['sample']).exists())} of {len(regions)} "
                                   f"samples missing after unpacking (looked under {sfz_path.parent})")
        if not regions:
            raise CatalogError(f"{instrument_id}: no playable regions in {sfz_path.name}")
        keep = regions if all_layers else _layer(regions, velocity)
    else:
        folder = paths.home() / "libraries" / entry["library"]
        sfz_path = folder / entry["sfz"]
        _get_files(entry["library"], folder, [entry["sfz"]], quiet=quiet)
        regions = sfz.parse(sfz_path)
        if not regions:
            raise CatalogError(f"{instrument_id}: no playable regions in {entry['sfz']}")
        keep = regions if all_layers else _layer(regions, velocity)
        _get_files(entry["library"], folder.resolve(), [Path(r["sample"]).relative_to(folder.resolve()).as_posix() for r in keep],
                   label=instrument_id, quiet=quiet)
    notes = []
    keep = _converted(keep, instrument_id, notes)
    if not quiet:
        for note in notes:
            print(f"  {note}", file=sys.stderr)
    if not keep:
        raise CatalogError(f"{instrument_id}: " + "; ".join(notes))
    attack, release = sfz.envelope(keep, sfz.ONE_SHOT_RELEASE if entry["kind"] == "drums" and library.get("archive") else .3)
    installed = {k: entry[k] for k in ("id", "name", "kind", "tags", "description")}
    installed.update(source=entry["library"], license=library["license"], credit=library.get("credit", ""), allLayers=bool(all_layers),
                     attack=attack, release=release, regions=[{k: r[k] for k in ("sample", "lo", "hi", "key", "lovel", "hivel", "volume", "seq")} for r in keep])
    catalog = load()
    catalog["instruments"][instrument_id] = installed
    save(catalog)
    return dict(installed, status="installed")


# ---------- scanning folders on this computer ----------

def _slug(text):
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "x"


NOTE_LAYER_RE = re.compile(r"^([A-Ga-g](?:#{1,2}|b{1,2}|s)?-?\d)v(\d{1,3})$")      # A0v1, C4v16, F#3v1: note + layer


def _note_in_name(stem):
    for token in re.split(r"[_\-\s.]+", stem):
        if NOTE_RE.match(token):
            return note_number(token)
        m = NOTE_LAYER_RE.match(token)
        if m:
            return note_number(m.group(1))
    return None


def _velocity_in_name(stem):
    for token in re.split(r"[_\-\s.]+", stem.lower()):
        if token in VELOCITY_WORDS:
            return VELOCITY_WORDS[token]
        m = re.fullmatch(r"(?:v|vel|dyn|layer)(\d{1,3})", token) or NOTE_LAYER_RE.match(token)
        if m:
            return int(m.group(m.lastindex))
    return 0


def _round_robin(stem):
    m = re.search(r"(?:rr|_)(\d)$", stem.lower())
    return int(m.group(1)) if m else 1


def _drum_in_name(stem):
    words = _words(stem.replace("_", " "))
    joined = "-".join(words)
    for alias in sorted(DRUMS, key=len, reverse=True):
        if alias in words or alias in joined:
            return DRUMS[alias]
    for word, key in (("bassdrum", 36), ("bdrum", 36), ("kick", 36), ("snare", 38), ("hihat", 42), ("hat", 42), ("cymbal", 49),
                      ("crash", 49), ("ride", 51), ("tom", 47), ("clap", 39), ("shaker", 70), ("tamb", 54), ("cowbell", 56)):
        if word in joined.replace("-", ""):
            return key
    return None


def _layer_by_rank(files):
    """For note-named sample sets: maps each file's velocity token to a velocity range so _layer can pick one."""
    levels = sorted({f[2] for f in files})
    width = 128 // max(1, len(levels))
    ranges = {lvl: (i * width, 127 if i == len(levels) - 1 else (i + 1) * width - 1) for i, lvl in enumerate(levels)}
    return ranges


LICENSES = (    # (pattern, license name, needs credit), the first match wins
    (r"\bCC[\s-]*BY[\s-]*SA[\s-]*(\d\.\d)|Attribution[\s-]*Share\s*Alike\s*(\d\.\d)", "CC BY-SA {}", True),
    (r"\bCC[\s-]*BY[\s-]*NC[^\n]*?(\d\.\d)|Attribution[\s-]*Non\s*Commercial[^\n]*?(\d\.\d)", "CC BY-NC {}", True),
    (r"\bCC[\s-]*BY[\s-]*(\d\.\d)|Creative Commons Attribution\s*(\d\.\d)|Attribution\s+(\d\.\d)\s+International", "CC BY {}", True),
    (r"\bCC[\s-]*0\b|CC0|Creative Commons Zero|public domain dedication|\bpublic domain\b", "CC0 1.0", False),
    (r"GNU GENERAL PUBLIC LICENSE[\s\S]{0,200}?Version (\d)", "GPL-{}.0", True),
    (r"\bGPL[\s-]*v?(\d)", "GPL-{}.0", True),
    (r"\bMIT License\b|Permission is hereby granted, free of charge", "MIT", True),
)
UNKNOWN_LICENSE = "see the library's own license"


def _license_texts(path, root):
    """(license files, other notes) that may state an instrument's license and author: LICENSE/COPYING files and README/CREDITS
    files next to it and in the folders above it up to the scanned folder, and the comment lines at the top of an SFZ."""
    licenses, notes = [], []
    if path.suffix.lower() == ".sfz":
        head = path.read_text(encoding="utf-8", errors="replace")[:4000]
        notes.append("\n".join(l.strip().lstrip("/").strip() for l in head.splitlines() if l.strip().startswith("//")))
    folder = path.parent if path.is_file() else path
    while True:
        for f in sorted(folder.iterdir()) if folder.is_dir() else []:
            if f.is_file() and f.stat().st_size < 200_000:
                if re.match(r"(licen[cs]e|copying)", f.name, re.I):
                    licenses.append(f.read_text(encoding="utf-8", errors="replace"))
                elif re.match(r"(readme|credits?|about)", f.name, re.I):
                    notes.append(f.read_text(encoding="utf-8", errors="replace"))
        if folder == root or root not in folder.parents:
            break
        folder = folder.parent
    return "\n".join(licenses), "\n".join(notes)


CREDIT_PATTERNS = (r"^\s*author\s*:\s*", r"\b(?:created|made|recorded|sampled|programmed|mapped|performed)\s+by\s+",
                   r"\bcopyright\s*(?:\(c\)|©)?\s*(?:\d{4}(?:\s*[-–,]\s*\d{4})*)?\s*")


def _credit(text, patterns=CREDIT_PATTERNS):
    """The author named in a README or SFZ comment ("Author: X", "recorded by X", "Copyright 2014 X"), or ""."""
    for pattern in patterns:
        m = re.search(pattern + r"([^\n<>;(]{3,80})", text, re.I | re.M)
        if m:
            name = re.split(r"(?<=[a-z]{2})\.\s|\s+(?:from|with|for|under|and is|is)\s|,\s", m.group(1))[0]
            name = name.strip(" .,:-")
            if len(name) >= 3 and name[0].isupper() and not re.search(r"rights|license|work", name, re.I):
                return name
    return ""


def _license(path, root):
    """(license, credit, needs credit) read from the files near an instrument; (UNKNOWN_LICENSE, credit, False) when nothing says.
    A LICENSE file wins over what a README says (a README may name the license of an image or of an original it was made from)."""
    licenses, notes = _license_texts(path, root)
    credit = _credit(notes) or _credit(licenses, CREDIT_PATTERNS[-1:])      # a LICENSE file's own copyright line
    for text in (licenses, notes):
        for pattern, name, attribution in LICENSES:
            m = re.search(pattern, text, re.I)
            if m:
                version = next((g for g in m.groups() if g), "") if m.groups() else ""
                return (name.format(version).strip() if "{}" in name else name), credit, attribution
    return UNKNOWN_LICENSE, credit, False


CONVERTIBLE = (".flac", ".ogg", ".oga")


def _as_wav(source, quiet=True):
    """A FLAC/OGG sample as a WAV the engine reads, converted once into ~/.notewright/converted/ (the original is not touched; the
    rate stays, FLAC keeps its bit depth, OGG becomes 24-bit). Uses the soundfile package, else ffmpeg; None when neither exists."""
    source = Path(source)
    folder = paths.home() / "converted" / hashlib.sha1(str(source.resolve().parent).encode("utf-8")).hexdigest()[:16]
    target = folder / (source.stem + ".wav")
    if target.exists() and target.stat().st_mtime >= source.stat().st_mtime:
        return target
    folder.mkdir(parents=True, exist_ok=True)
    temp = target.with_suffix(".part.wav")
    try:
        import soundfile
        info = soundfile.info(str(source))
        data, rate = soundfile.read(str(source), dtype="float32", always_2d=True)
        soundfile.write(str(temp), data, rate, subtype="PCM_16" if info.subtype in ("PCM_16", "PCM_S8", "PCM_U8") else "PCM_24")
    except ImportError:
        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg:
            return None
        bits = "16"
        probe = shutil.which("ffprobe")
        if probe:
            out = subprocess.run([probe, "-v", "error", "-select_streams", "a:0", "-show_entries", "stream=bits_per_raw_sample,sample_fmt",
                                  "-of", "csv=p=0", str(source)], capture_output=True, text=True, encoding="utf-8", errors="replace").stdout
            bits = "16" if out.strip().startswith(("16", "s16")) or ",s16" in out else "24"
        result = subprocess.run([ffmpeg, "-v", "error", "-y", "-i", str(source), "-c:a", f"pcm_s{bits}le", str(temp)],
                                capture_output=True, text=True, encoding="utf-8", errors="replace")
        if result.returncode != 0:
            raise CatalogError(f"ffmpeg could not convert {source.name}: {result.stderr.strip()[-300:]}")
    temp.replace(target)
    return target


def _converted(regions, label, warnings):
    """Regions whose FLAC/OGG samples were converted to WAV; the others are left out with a warning when no decoder exists."""
    other = [r for r in regions if Path(r["sample"]).suffix.lower() in CONVERTIBLE and Path(r["sample"]).exists()]
    if not other:
        return regions
    done, failed = {}, False
    for r in other:
        if r["sample"] in done:
            continue
        wav = _as_wav(r["sample"])
        if wav is None:
            failed = True
            break
        done[r["sample"]] = str(wav)
    if failed:
        kinds = "/".join(sorted({Path(r["sample"]).suffix.lstrip(".").upper() for r in other}))
        warnings.append(f"{label}: {len(other)} {kinds} samples skipped: `pip install soundfile` (or install ffmpeg) and scan again, "
                        "or convert them to WAV")
        return [r for r in regions if r not in other]
    warnings.append(f"{label}: {len(done)} FLAC/OGG samples converted to WAV in {paths.home() / 'converted'}")
    return [dict(r, sample=done.get(r["sample"], r["sample"])) for r in regions]


def _relocate(regions, sfz_path, missing):
    """Samples an SFZ names that are not where it says: look for the same file names under the SFZ's folder. If every missing one
    is found exactly once, use those files (the SFZ itself is not changed). Returns (regions, folder used or None)."""
    wanted = {Path(r["sample"]).name.lower() for r in missing}
    seen = {}
    for f in sfz_path.parent.rglob("*"):
        if f.is_file() and f.name.lower() in wanted:
            seen.setdefault(f.name.lower(), []).append(f.resolve())
    if not all(len(seen.get(n, [])) == 1 for n in wanted):
        return regions, None
    moved = [dict(r, sample=str(seen[Path(r["sample"]).name.lower()][0])) if r in missing else r for r in regions]
    return moved, seen[next(iter(wanted))][0].parent


def scan(folder, library=None, warnings=None):
    """Registers every instrument found under a folder on this computer. Returns the installed entries; warnings (a list) gets
    what could not be used and why (samples an SFZ names but that are missing, FLAC/OGG samples, pedal regions left out)."""
    folder = Path(folder).expanduser().resolve()
    if not folder.is_dir():
        raise CatalogError(f"not a folder: {folder}")
    warnings = warnings if warnings is not None else []
    library = _slug(library or folder.name)
    found, used, intended = [], set(), {}
    # 1) SFZ instruments (not the files other SFZs #include: they are parts of those)
    sfz_files = sorted(folder.rglob("*.sfz"))
    pulled_in = set()
    for path in sfz_files:
        try:
            pulled_in |= sfz.includes(path)
        except (OSError, ValueError):
            pass
    for path in sfz_files:
        if path.resolve() in pulled_in:
            continue
        skipped = {}
        try:
            parsed = sfz.parse(path, skipped)
        except Exception as error:  # keep scanning
            warnings.append(f"{path.relative_to(folder)}: not read ({error})")
            continue
        intended.setdefault(path.parent, set()).update(
            [Path(r["sample"]).name.lower() for r in parsed] + [Path(x).name.lower() for x in skipped.get("samples", [])])
        if not parsed:
            continue
        name = path.relative_to(folder)
        if skipped.get("controller"):
            warnings.append(f"{name}: {skipped['controller']} regions played by a controller (pedal noises) left out")
        other = [r for r in parsed if Path(r["sample"]).suffix.lower() not in (".wav",) + CONVERTIBLE]
        if other:
            kinds = "/".join(sorted({Path(r["sample"]).suffix.lstrip(".").upper() or "?" for r in other}))
            warnings.append(f"{name}: {len(other)} {kinds} samples skipped: only WAV, FLAC and OGG are read")
        wav = [r for r in parsed if Path(r["sample"]).suffix.lower() in (".wav",) + CONVERTIBLE]
        missing = [r for r in wav if not Path(r["sample"]).exists()]
        if missing:
            wav, moved_to = _relocate(wav, path, missing)
            if moved_to:
                warnings.append(f"{name}: its samples are not under {Path(missing[0]['sample']).parent}; using the same files found "
                                f"in {moved_to}")
        found_here = [r for r in wav if Path(r["sample"]).exists()]
        if len(found_here) < len(wav):
            looked = Path(next(r for r in wav if not Path(r["sample"]).exists())["sample"]).parent
            warnings.append(f"{name}: {len(found_here)} of {len(wav)} samples found (looked under {looked})")
        regions = _converted(found_here, str(name), warnings)
        if not regions:
            continue
        used.update(r["sample"] for r in regions)
        drums = all(r["lo"] == r["hi"] for r in regions) and len({r["lo"] for r in regions}) > 3 and \
            any(k in path.stem.lower() for k in ("drum", "kit", "perc"))
        attack, release = sfz.envelope(regions, sfz.ONE_SHOT_RELEASE if drums else .3)
        license, credit, _ = _license(path, folder)
        found.append({"id": f"local:{library}/{_slug(path.stem)}", "name": path.stem, "kind": "drums" if drums else "melodic",
                      "source": "local", "path": str(path), "tags": _words(path.stem) + _words(path.parent.name),
                      "description": f"SFZ {path.relative_to(folder)}", "license": license, "credit": credit,
                      "attack": attack, "release": release,
                      "regions": [{k: r[k] for k in ("sample", "lo", "hi", "key", "lovel", "hivel", "volume", "seq")} for r in regions]})
    # 2) a graze Instruments~ library (sessions/*.json + samples/)
    if (folder / "sessions").is_dir():
        for session in sorted((folder / "sessions").glob("session-*.json")):
            for e in json.loads(session.read_text(encoding="utf-8")).get("instruments", []):
                sample = folder / "samples" / e.get("file", "")
                if e.get("removed") or not sample.exists():
                    continue
                used.add(str(sample.resolve()))
                found.append({"id": f"local:{library}/{_slug(e['instrumentId'])}", "name": e["instrumentId"], "kind": "melodic",
                              "source": "local", "tags": _words(e["instrumentId"]) + ["graze", "game"], "license": e.get("license", ""),
                              "description": f"graze instrument {e['instrumentId']} ({e.get('patch', '')})", "attack": .005, "release": .2,
                              "regions": [{"sample": str(sample.resolve()), "lo": 0, "hi": 127, "key": e.get("rootKey", 60),
                                           "lovel": 0, "hivel": 127, "volume": 0, "seq": 1}]})
    # 3) loose WAVs: note-named sets per folder become multi-sample instruments; drum words become kits; others one-shots
    by_folder = {}
    for path in sorted(folder.rglob("*.wav")):
        if str(path.resolve()) in used:
            continue
        if any(path.name.lower() in names and (parent == path.parent or parent in path.parents) for parent, names in intended.items()):
            continue                     # a sample an SFZ above it names: part of that instrument, not a one-shot of its own
        try:
            wavinfo.info(path)
        except ValueError:
            continue
        by_folder.setdefault(path.parent, []).append(path)
    for parent, files in by_folder.items():
        named = [(f, _note_in_name(f.stem), _velocity_in_name(f.stem), _round_robin(f.stem)) for f in files]
        pitched = [n for n in named if n[1] is not None]
        tag_words = _words(str(parent.relative_to(folder))) if parent != folder else _words(folder.name)
        if len(pitched) >= 2:
            ranges = _layer_by_rank(pitched)
            keys = sorted({n[1] for n in pitched})
            regions = []
            for f, key, vel, rr in pitched:
                i = keys.index(key)
                lo = 0 if i == 0 else (keys[i - 1] + key) // 2 + 1
                hi = 127 if i == len(keys) - 1 else (key + keys[i + 1]) // 2
                regions.append({"sample": str(f.resolve()), "lo": lo, "hi": hi, "key": key, "lovel": ranges[vel][0],
                                "hivel": ranges[vel][1], "volume": 0, "seq": rr})
            name = parent.name if parent != folder else folder.name
            license, credit, _ = _license(parent, folder)
            found.append({"id": f"local:{library}/{_slug(str(parent.relative_to(folder)) if parent != folder else name)}", "name": name,
                          "kind": "melodic", "source": "local", "tags": tag_words, "description": f"{len(keys)} pitched samples in {parent}",
                          "license": license, "credit": credit, "attack": .005, "release": .3, "regions": regions})
            continue
        drums = [(f, _drum_in_name(f.stem)) for f in files]
        kit = {}
        for f, key in drums:
            if key is not None and key not in kit:
                kit[key] = f
        if len(kit) >= 2:
            license, credit, _ = _license(parent, folder)
            found.append({"id": f"local:{library}/{_slug(parent.name)}-kit", "name": parent.name + " kit", "kind": "drums", "source": "local",
                          "tags": tag_words + ["drums", "kit"], "description": f"drum kit from {parent}", "license": license, "credit": credit,
                          "attack": .001, "release": sfz.ONE_SHOT_RELEASE,           # one-shots ring to their end
                          "regions": [{"sample": str(f.resolve()), "lo": k, "hi": k, "key": k, "lovel": 0, "hivel": 127, "volume": 0, "seq": 1}
                                      for k, f in sorted(kit.items())]})
        for f in files:
            if f in kit.values():
                continue
            found.append({"id": f"local:{library}/{_slug(f.stem)}", "name": f.stem, "kind": "melodic", "source": "local",
                          "tags": _words(f.stem) + tag_words + ["one-shot"], "description": f"one-shot sample {f}",
                          "license": "see the file's own license", "attack": .002, "release": .2,
                          "regions": [{"sample": str(f.resolve()), "lo": 0, "hi": 127, "key": 60, "lovel": 0, "hivel": 127, "volume": 0, "seq": 1}]})
    catalog = load()
    for e in found:
        catalog["instruments"][e["id"]] = e
    save(catalog)
    return found


def add_file(instrument_id, sample, root=60, tags=()):
    sample = Path(sample).expanduser().resolve()
    wavinfo.info(sample)
    entry = {"id": instrument_id if ":" in instrument_id else "local:" + instrument_id, "name": sample.stem, "kind": "melodic",
             "source": "local", "tags": list(tags) + _words(sample.stem), "description": f"sample {sample}", "license": "",
             "attack": .005, "release": .3,
             "regions": [{"sample": str(sample), "lo": 0, "hi": 127, "key": int(root), "lovel": 0, "hivel": 127, "volume": 0, "seq": 1}]}
    catalog = load()
    catalog["instruments"][entry["id"]] = entry
    save(catalog)
    return entry


def add_voice(instrument_id, path):
    """Registers an instrument synthesized from a voice definition (JSON file, see additive.py); no recording is involved."""
    try:
        voice = json.loads(Path(path).expanduser().read_text(encoding="utf-8-sig"))
        additive.check(voice)
    except (OSError, ValueError) as error:
        raise CatalogError(f"{path}: {error}")
    full = instrument_id if ":" in instrument_id else "local:" + instrument_id
    if not full.startswith("local:"):
        raise CatalogError(f"'{instrument_id}': your own voices are local: instruments (e.g. local:my-bell)")
    catalog = load()
    # A changed voice goes to a new folder: songs rendered with the old one keep their files until they compile again.
    text = json.dumps(voice, sort_keys=True).encode("utf-8")
    folder = paths.home() / "libraries" / "voices" / f"{_slug(full[6:])}-{hashlib.sha256(text).hexdigest()[:8]}"
    entry = synthkit.add_voice(full, voice, folder)
    for region in entry["regions"]:
        region.update(volume=0, seq=1)
    entry["tags"] = entry["tags"] + _words(full[6:])
    catalog["instruments"][full] = entry
    save(catalog)
    return entry


def remove(instrument_id):
    catalog = load()
    if catalog["instruments"].pop(instrument_id, None) is None:
        raise CatalogError(f"'{instrument_id}' is not in the local catalog")
    save(catalog)


# ---------- use in songs ----------

def resolve(use, auto_fetch=True):
    """Spec instrument reference → installed entry. Forms: 'synth:pad', 'vsco2:harp', 'local:lib/x', 'find:warm pad',
    'file:/path/x.wav' (root 60 unless {'use':..., 'root':N}), 'sfz:/path/x.sfz', 'dir:/folder' (note-named WAV set)."""
    options = use if isinstance(use, dict) else {"use": use}
    ref = options.get("use") or ("find:" + options["find"] if "find" in options else None)
    if not ref:
        raise CatalogError(f"instrument needs 'use' or 'find': {use}")
    layers = options.get("layers")
    if layers not in (None, "one", "all"):
        raise CatalogError('"layers" is "all" (every velocity layer: soft notes play the soft recordings) or "one" (the default)')
    kind = options.get("kind")
    if ref.startswith("find:"):
        hits = find(ref[5:], kind=kind, limit=1)
        if not hits:
            raise CatalogError(f"no instrument matches '{ref[5:]}' (see: instruments list)")
        ref = hits[0]["id"]
    if ref.startswith("file:"):
        path = Path(ref[5:]).expanduser().resolve()
        wavinfo.info(path)
        root = int(options.get("root", 60))
        return {"id": ref, "name": path.stem, "kind": kind or "melodic", "source": "file", "tags": [], "license": "", "attack": .005,
                "release": .3, "regions": [{"sample": str(path), "lo": 0, "hi": 127, "key": root, "lovel": 0, "hivel": 127, "volume": 0, "seq": 1}]}
    if ref.startswith("sfz:"):
        regions = sfz.parse(Path(ref[4:]).expanduser())
        attack, release = sfz.envelope(regions, sfz.ONE_SHOT_RELEASE if kind == "drums" else .3)
        return {"id": ref, "name": Path(ref[4:]).stem, "kind": kind or "melodic", "source": "file", "tags": [], "license": "",
                "attack": attack, "release": release, "regions": regions}
    if ref.startswith("dir:"):
        found = scan(ref[4:], library="dir-" + _slug(Path(ref[4:]).name))
        if not found:
            raise CatalogError(f"no instrument found in {ref[4:]}")
        return dict(found[0], status="installed")
    # Legacy portable song files from the standalone bank. Prefer their original scan if present.
    if ref.startswith(("local:orchard/", "local:glasshouse8/")) and ref not in load()["instruments"]:
        slug = ref.split("/", 1)[1]
        slug = {"willowpiano": "willow-piano", "lindencello": "linden-cello"}.get(slug, slug)
        if slug in orchard.definitions():
            ref = "orchard:" + slug
    entry = get(ref)
    if ref.startswith("orchard:"):
        if entry["status"] != "installed":
            if not auto_fetch:
                raise CatalogError(f"{ref} is not cached. Run instruments fetch {ref} first")
            print(f"synthesizing {ref} locally ...", file=sys.stderr)
            entry = orchard.materialize(entry)
        return dict(entry, layers=layers or "all") if entry["kind"] == "melodic" else entry
    if entry["status"] != "installed":
        if not auto_fetch:
            raise CatalogError(f"'{ref}' is not downloaded yet (run: instruments fetch {ref})")
        print(f"downloading {ref} ...", file=sys.stderr)
        entry = fetch(ref, velocity=int(options.get("velocity", 100)), all_layers=layers == "all")
    elif layers == "all" and entry.get("source") in registry()["libraries"] and not entry.get("allLayers"):
        if not auto_fetch:
            raise CatalogError(f"'{ref}' was downloaded with one velocity layer (run: instruments fetch {ref} --all-layers)")
        print(f"downloading every velocity layer of {ref} ...", file=sys.stderr)
        entry = fetch(ref, all_layers=True, refresh=True)
    for r in entry["regions"]:
        if r["sample"].startswith(str(synthkit.folder())):
            synthkit.ensure(Path(r["sample"]))
    return dict(entry, layers="all") if layers == "all" else entry


def choose_regions(entry, velocity=100, layers=False):
    """One region per key zone (velocity layer nearest the target, first round robin), sorted by key; with layers, every velocity
    layer of each zone (first round robin)."""
    if not layers:
        return sorted(_layer(entry["regions"], velocity), key=lambda r: (r["lo"], r["key"]))
    first = {}
    for r in entry["regions"]:
        first.setdefault((r["lo"], r["hi"], r["lovel"], r["hivel"]), r if r.get("seq", 1) == 1 else None)
        if first[(r["lo"], r["hi"], r["lovel"], r["hivel"])] is None and r.get("seq", 1) == 1:
            first[(r["lo"], r["hi"], r["lovel"], r["hivel"])] = r
    chosen = [r or next(x for x in entry["regions"] if (x["lo"], x["hi"], x["lovel"], x["hivel"]) == k) for k, r in first.items()]
    return sorted(chosen, key=lambda r: (r["lo"], r["key"], r["lovel"]))
