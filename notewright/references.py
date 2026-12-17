"""Private, evidence-based reference library shared by plugin hosts."""
from contextlib import closing
import hashlib
import json
from pathlib import Path
import re
import sqlite3
from urllib.parse import urlsplit

from . import __version__, paths, reference_analysis as analysis

VERSION = "notewright/" + __version__ + " refs/1"
SCHEMA = """
CREATE TABLE IF NOT EXISTS songs(
 id INTEGER PRIMARY KEY AUTOINCREMENT, identity TEXT UNIQUE, title TEXT, artist TEXT, edition TEXT,
 family TEXT, tags TEXT, source TEXT, file TEXT, hash TEXT UNIQUE, status TEXT, error TEXT, measurement TEXT, tool TEXT);
CREATE TABLE IF NOT EXISTS runs(
 id INTEGER PRIMARY KEY AUTOINCREMENT, project TEXT, version TEXT, brief TEXT, used TEXT, applied TEXT, output TEXT,
 created TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS items(
 id INTEGER PRIMARY KEY AUTOINCREMENT, song INTEGER REFERENCES songs(id) ON DELETE SET NULL,
 via TEXT, location TEXT, detail TEXT, idea TEXT, url TEXT, edition TEXT, certainty TEXT, tool TEXT,
 state TEXT, quote TEXT, tags TEXT, project TEXT, run INTEGER REFERENCES runs(id) ON DELETE SET NULL,
 created TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE INDEX IF NOT EXISTS by_song ON items(song);
"""
STATES = ("like", "dislike", "hold", "reject")
PUBLIC = "id,title,artist,edition,tags,status,error"


def _json(data):
    return json.dumps(data, ensure_ascii=False, allow_nan=False)


def _rows(db, sql, args=()):
    return [dict(r) for r in db.execute(sql, args)]


def _one(db, table, key):
    row = db.execute(f"SELECT * FROM {table} WHERE id=?", (key,)).fetchone()
    if row is None:
        raise ValueError(f"Unknown {table} id {key}")
    return dict(row)


def _hash(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _web(value):
    parts = urlsplit(value)
    return parts.scheme in ("http", "https") and bool(parts.hostname)


def _item(db, song, via, detail, *, location="", idea="", url="", edition="", certainty="reported",
          state=None, quote="", tags="", project="", run=None):
    if not detail.strip():
        raise ValueError("Empty observation")
    state = state or ("suggestion" if idea.strip() else "note")
    values = dict(song=song, via=via, location=location, detail=detail, idea=idea, url=url, edition=edition,
                  certainty=certainty, tool=VERSION, state=state, quote=quote, tags=tags, project=project, run=run)
    # A repeated import must not revive a dismissed observation.
    keys = ("song", "via", "location", "detail", "idea", "url", "edition", "run", "project", "tags")
    where = " AND ".join(f"{k} IS :{k}" for k in keys)
    prior = db.execute("SELECT id FROM items WHERE " + where, values).fetchone()
    if prior:
        return prior[0]
    return db.execute(f"INSERT INTO items ({','.join(values)}) VALUES ({','.join(':'+k for k in values)})", values).lastrowid


def _register(db, value, a):
    url = _web(value)
    path = Path(value).expanduser() if not url else None
    local = path is not None and (path.is_file() or path.suffix.lower() in analysis.AUDIO | analysis.SCORES
                                   or path.is_absolute())
    filename = str(path.resolve()) if local else ""
    digest = _hash(path) if local and path.is_file() else None
    title = a.title or (path.stem if local else value)
    family = (a.family or (a.artist + "|" + title)).strip().casefold()
    identity = ("sha256:" + digest if digest else
                _json([filename or (value if url else family), a.edition.casefold()]))
    status = "queued" if digest else "waiting"
    error = "" if digest else ("file unavailable" if local else "needs audio, score or source evidence")
    db.execute("INSERT OR IGNORE INTO songs(identity,title,artist,edition,family,tags,source,file,hash,status,error) "
               "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
               (identity, title, a.artist, a.edition, family, a.tags, filename or value, filename, digest, status, error))
    key = db.execute("SELECT id FROM songs WHERE identity=? OR hash=?", (identity, digest)).fetchone()[0]
    if a.tags:
        db.execute("UPDATE songs SET tags=? WHERE id=?", (a.tags, key))
    if a.note:
        _item(db, key, "user", a.note, location=a.at, quote=a.note, tags=a.tags)
    return key


def _resume(db, ids):
    songs = _rows(db, "SELECT * FROM songs WHERE status!='ready' AND file!='' ORDER BY id")
    for song in songs:
        key = song["id"]
        if ids and key not in ids:
            continue
        try:
            if not song["measurement"]:
                path = Path(song["file"])
                digest = _hash(path)
                if song["hash"] and digest != song["hash"]:
                    raise ValueError("File changed. Add the new version separately or attach the original.")
                data = analysis.measure(path)
                if _hash(path) != digest:
                    raise ValueError("File changed during analysis")
                with db:
                    db.execute("UPDATE songs SET measurement=?,tool=?,hash=?,status='measured',error='' WHERE id=?",
                               (_json(data), VERSION, digest, key))
            else:
                data = json.loads(song["measurement"])
            with db:
                for at, fact, idea in analysis.transitions(data):
                    _item(db, key, data["via"], fact, location=at, idea=idea, edition=song["edition"],
                          certainty="estimated" if data["via"] == "wave" else "score")
                db.execute("UPDATE songs SET status='ready',error='' WHERE id=?", (key,))
        except Exception as exc:  # A broken file must not discard the rest of a batch.
            with db:
                db.execute("UPDATE songs SET status='retry',error=? WHERE id=?", (str(exc)[:400], key))
    return _list(db, ids)


def _list(db, ids):
    songs = _rows(db, f"SELECT {PUBLIC} FROM songs ORDER BY id")
    selected = [s for s in songs if not ids or s["id"] in ids]
    if ids and len(set(ids)) != len(selected):
        raise ValueError("Unknown song ID")
    return {"songs": selected, "ok": all(s["status"] != "retry" for s in selected)}


def _tokens(text):
    return {t for t in re.findall(r"[\w가-힣]+", text.casefold()) if len(t) > 1}


def _ideas(db, a):
    query = _tokens(a.brief + " " + a.tags)
    blocked = {tuple(row) for row in db.execute(
        """SELECT DISTINCT s.family,i.idea FROM items i JOIN songs s ON s.id=i.song
           WHERE i.state IN ('reject','hold') AND (i.project='' OR i.project=?)""", (a.project,))}
    candidates = []
    for r in _rows(db, """SELECT i.*,s.title,s.artist,s.family,s.tags AS context FROM items i
                      LEFT JOIN songs s ON i.song=s.id WHERE i.state IN ('like','dislike','suggestion')"""):
        if r["project"] and r["project"] != a.project:
            continue
        if r["state"] == "suggestion" and (r["family"], r["idea"]) in blocked:
            continue
        context = " ".join(filter(None, [r["tags"] or r["context"], r["title"], r["artist"]]))
        overlap = len(query & _tokens(context))
        if not r["project"] and not overlap:
            if r["tags"] or r["context"] or not query & _tokens(r["idea"] + " " + r["quote"]):
                continue
        priority = 2 if r["project"] else 1 if r["state"] != "suggestion" else 0
        order = -r["id"] if r["state"] == "suggestion" else r["id"]
        candidates.append((priority, overlap, order, r))
    result, used, families = [], set(), set()
    for _, _, _, r in sorted(candidates, reverse=True):
        idea = r["idea"] or r["quote"]
        if idea in used or (not a.all and r["state"] == "suggestion" and r["family"] in families):
            continue
        used.add(idea)
        families.add(r["family"])
        result.append({k: r[k] for k in ("id", "song", "title", "edition", "via", "location", "detail", "idea",
                                         "certainty", "state", "quote", "project", "url") if r[k]})
        if not a.all and len(result) >= a.limit:
            break
    return {"enabled": True, "ideas": result}


def _compare(db, ids):
    songs = _list(db, ids)["songs"]
    groups = {}
    for song in songs:
        key = song["id"]
        row = _one(db, "songs", key)
        if row["measurement"]:
            m = json.loads(row["measurement"])
            song["summary"] = {k: m[k] for k in ("via", "tempo", "keyEstimate", "meter") if k in m}
            song["sections"] = len(m.get("sections", []))
        for i in _rows(db, "SELECT * FROM items WHERE song=? AND state NOT IN ('hold','reject') AND idea!=''", (key,)):
            groups.setdefault(i["idea"], {}).setdefault(row["family"], {"song": key, "item": i["id"], "at": i["location"]})
    return {"songs": songs, "techniques": [{"idea": k, "distinctWorks": len(v), "examples": list(v.values())}
                                            for k, v in sorted(groups.items(), key=lambda t: -len(t[1]))]}


def _execute(db, a):
    op = a.action
    if op == "add":
        if len(a.sources) > 1 and (a.title or a.note):
            raise ValueError("Use a separate add for a specific title or note")
        return _list(db, [_register(db, s, a) for s in a.sources])
    if op == "resume":
        if a.ids:
            _list(db, a.ids)
        return _resume(db, a.ids)
    if op == "list":
        return _list(db, [])
    if op == "compare":
        return _compare(db, a.ids)
    if op == "show":
        song = _one(db, "songs", a.id)
        measurement = json.loads(song.pop("measurement") or "null")
        if measurement and not a.full:
            measurement.pop("tracks", None)
            if "sections" in measurement:
                measurement["sections"] = [{k: s[k] for k in ("seconds", "levelDb", "brightHz", "onsetsPerBeat") if k in s}
                                           for s in measurement["sections"]]
        return {"song": song, "analysis": measurement, "items": _rows(db, "SELECT * FROM items WHERE song=?", (a.id,))}
    if op == "attach":
        song = _one(db, "songs", a.id)
        path = Path(a.file).expanduser().resolve()
        digest = _hash(path)
        if song["hash"] and digest != song["hash"]:
            raise ValueError("Different recording. Add it separately.")
        if db.execute("SELECT id FROM songs WHERE hash=? AND id!=?", (digest, a.id)).fetchone():
            raise ValueError("Recording already registered")
        db.execute("UPDATE songs SET file=?,hash=?,status=CASE WHEN measurement IS NULL THEN 'queued' ELSE status END,"
                   "error='' WHERE id=?", (str(path), digest, a.id))
        return _list(db, [a.id])
    if op == "observe":
        song = _one(db, "songs", a.id)
        if a.via in ("heard", "wave", "score") and not a.at.strip():
            raise ValueError("Include the observed time range or bars")
        if a.via == "web" and (not _web(a.url) or not a.edition):
            raise ValueError("Web evidence requires --url and --edition")
        if a.edition and song["edition"] and a.edition.casefold() != song["edition"].casefold():
            raise ValueError("Version mismatch. Register the other version separately.")
        item = _item(db, a.id, a.via, a.text, idea=a.idea, location=a.at, tags=a.tags, url=a.url,
                     edition=a.edition or song["edition"], certainty=a.certainty)
        if not song["file"]:
            db.execute("UPDATE songs SET status='documented',error='' WHERE id=?", (a.id,))
        return {"item": item}
    if op == "ideas":
        return _ideas(db, a)
    if op == "review":
        old = _one(db, "items", a.id)
        if a.state in ("like", "dislike") and not a.quote.strip():
            raise ValueError("Include the listener's actual words with --quote")
        db.execute("UPDATE items SET state=?, quote=?, tags=?, project=?,detail=? WHERE id=?",
                   (a.state, a.quote or old["quote"], old["tags"] if a.tags is None else a.tags,
                    old["project"] if a.project is None else a.project,
                    a.quote if old["via"] == "user" and a.quote else old["detail"], a.id))
        return {"item": a.id, "state": a.state}
    if op == "items":
        return {"items": _rows(db, "SELECT * FROM items ORDER BY id")}
    if op == "log":
        for key in a.used:
            item = _one(db, "items", key)
            if item["state"] in ("reject", "hold", "note") or item["project"] not in ("", a.project):
                raise ValueError("Unavailable item for this project")
        key = db.execute("INSERT INTO runs(project,version,brief,used,applied,output) VALUES (?,?,?,?,?,?)",
                         (a.project, a.version, a.brief, _json(a.used), a.applied, a.output)).lastrowid
        return {"run": key}
    if op == "feedback":
        run = _one(db, "runs", a.run)
        if a.shared and not a.tags.strip():
            raise ValueError("Shared feedback needs context tags")
        item = _item(db, None, "user", a.text, state=a.state, quote=a.text, run=a.run, location=a.at,
                     project="" if a.shared else run["project"], tags=a.tags)
        return {"item": item}
    if op == "history":
        runs = _rows(db, "SELECT * FROM runs WHERE project=? ORDER BY id", (a.project,))
        for run in runs:
            run["used"] = json.loads(run["used"])
            run["feedback"] = _rows(db, "SELECT id,location,state,quote FROM items WHERE run=?", (run["id"],))
        return {"runs": runs}
    if op == "remove":
        table = {"song": "songs", "item": "items", "run": "runs"}[a.kind]
        _one(db, table, a.id)
        if table == "songs":
            db.execute("DELETE FROM items WHERE song=? AND state NOT IN ('like','dislike')", (a.id,))
            db.execute("UPDATE items SET detail=quote,idea='',location='',url='',edition='',via='user',certainty='reported' "
                       "WHERE song=?", (a.id,))
        if table == "runs":
            db.execute("DELETE FROM items WHERE run=?", (a.id,))
        db.execute(f"DELETE FROM {table} WHERE id=?", (a.id,))
        return {"removed": a.id}


def run(args):
    if args.action == "ideas" and args.off:
        return {"ok": True, "enabled": False, "ideas": []}
    try:
        with closing(sqlite3.connect(paths.home() / "reference-taste.sqlite", timeout=10)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            db.executescript(SCHEMA)
            with db:
                return dict({"ok": True}, **_execute(db, args))
    except (sqlite3.Error, OSError) as exc:
        raise ValueError(str(exc)) from exc


def add_parser(sub):
    root = sub.add_parser("refs", help="private song library, analysis, contextual ideas and project feedback")
    actions = root.add_subparsers(dest="action", required=True)
    p = actions.add_parser("add", help="register files, titles or URLs, then run resume")
    p.add_argument("sources", nargs="+")
    for key in ("title", "artist", "edition", "family", "tags", "note", "at"):
        p.add_argument("--" + key, default="")
    for action in ("resume", "compare"):
        actions.add_parser(action).add_argument("ids", nargs="*", type=int)
    for action in ("list", "items"):
        actions.add_parser(action)
    show, attach, observe, review = [actions.add_parser(k) for k in ("show", "attach", "observe", "review")]
    for p in (show, attach, observe, review):
        p.add_argument("id", type=int)
    show.add_argument("--full", action="store_true")
    attach.add_argument("file")
    observe.add_argument("text")
    observe.add_argument("--via", choices=("heard", "web", "score", "wave"), required=True)
    for name in ("at", "idea", "url", "edition", "tags"):
        observe.add_argument("--" + name, default="")
    observe.add_argument("--certainty", choices=("estimated", "reported", "observed"), default="estimated")
    p = actions.add_parser("ideas")
    p.add_argument("brief")
    p.add_argument("--project", default="")
    p.add_argument("--tags", default="")
    count = p.add_mutually_exclusive_group()
    count.add_argument("--limit", type=int, choices=range(1, 21), default=4, help="how many matches, one idea per song")
    count.add_argument("--all", action="store_true", help="every match, with no limit in total or per song")
    p.add_argument("--off", action="store_true")
    review.add_argument("state", choices=STATES)
    review.add_argument("--quote", default="")
    review.add_argument("--tags")
    review.add_argument("--project")
    p = actions.add_parser("log")
    p.add_argument("project")
    for key in ("version", "brief", "applied", "output"):
        p.add_argument("--" + key, required=True)
    p.add_argument("--used", nargs="*", type=int, default=[])
    p = actions.add_parser("feedback")
    p.add_argument("run", type=int)
    p.add_argument("state", choices=("like", "dislike", "note"))
    p.add_argument("text")
    p.add_argument("--at", default="")
    p.add_argument("--tags", default="")
    p.add_argument("--shared", action="store_true")
    actions.add_parser("history").add_argument("project")
    p = actions.add_parser("remove")
    p.add_argument("kind", choices=("song", "item", "run"))
    p.add_argument("id", type=int)
