"""Offline DOCX review. Inputs, outputs and JSON are local, no remote API."""

import argparse
import os
from contextlib import contextmanager
import json
import re
import shutil
import stat
import sys
import tempfile
import time
from pathlib import Path

from document import make_doc, need
from evidence import Pages, compact, html, verify_page, read_page, validate_pair
from native import analyze, sha, snapshot, snapshot_bytes


def load(p):
    return json.loads(p.read_text("utf-8-sig"))


def save(p, obj):
    with p.open("x", encoding="utf8") as f:
        json.dump(obj, f, indent=2, ensure_ascii=False, allow_nan=False)


def clean(s, label):
    need(
        isinstance(s, str) and s.strip() and not re.search(r"[\x00-\x1f]", s),
        label + " needs one line",
    )
    return s


def inspect_file(doc, target):
    snap = snapshot(doc)
    report = {
        "schema": "review-inspect/1",
        "sha256": snap["hash"],
        "paragraphs": [
            {"paragraph": i, "text": r["a"], "original": r["b"], "comments": r["ids"]}
            for i, r in enumerate(snap["body"], 1)
        ],
        "comments": snap["comments"],
        "context": snap["context"],
    }
    save(target, report)
    return {
        "paragraphs": len(report["paragraphs"]),
        "comments": len(snap["comments"]),
        "sha256": snap["hash"],
    }


def identity(obj):
    return sha(
        compact({k: v for k, v in obj.items() if k not in ("id", "html_sha256")}).encode("utf8")
    )


def _folder_id(path):
    # Only absence is a definite negative. lexists() can hide access failures.
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        return None
    return info.st_dev, info.st_ino


def _digest(path):
    # Stream large evidence pages on retries (including Python 3.10).
    from hashlib import sha256
    h = sha256()
    with path.open("rb") as stream:
        for part in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(part)
    return h.hexdigest()


def _check_inputs(doc, source, reference, hashes):
    need(_digest(doc) == hashes["input"], "Input changed during build")
    for key, path in (("s", source), ("a", reference)):
        if path:
            need(_digest(Path(path)) == hashes["pdfs"][key], "PDF changed during build")


def _seal(directory, names):
    info = directory.lstat()
    need(stat.S_ISDIR(info.st_mode) and not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT,
         "Staged directory changed")
    paths = sorted(directory.iterdir(), key=lambda p: p.name)
    need([p.name for p in paths] == sorted(names), "Staged files changed before publish")
    for path in paths:
        info = path.lstat()
        need(stat.S_ISREG(info.st_mode) and info.st_nlink == 1
             and not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT,
             "Staged entry is not a private file")
    return stamp(directory, *paths), {p.name: _digest(p) for p in paths}


def _cleanup(scratch, owner, draft, sealed):
    # Never recurse into changed or foreign entries. A cleanup failure cannot
    # change a commit outcome, including the outer --pair-only workspace.
    try:
        need(_folder_id(scratch) == owner, "Temporary directory replaced")
        if _folder_id(draft) is not None:
            need(sealed and _seal(draft, sealed[1]) == sealed, "Unverified temporary files retained")
            for name in sealed[1]:
                (draft / name).unlink()
            draft.rmdir()
        scratch.rmdir()
    except (OSError, ValueError) as e:
        print(f"review: temporary folder cleanup incomplete: {scratch}: {e}", file=sys.stderr)


@contextmanager
def staged(target, check_source, expected):
    """Commit a validated group by one same-parent, no-replace Windows rename."""
    need(_folder_id(target) is None, "Choose a new output folder")
    target.parent.mkdir(parents=True, exist_ok=True)
    scratch = Path(tempfile.mkdtemp(prefix=".review-", dir=target.parent))
    owner = _folder_id(scratch)
    draft = scratch / "files"
    sealed = None
    try:
        draft.mkdir()
        stage_id = _folder_id(draft)
        need(stage_id is not None, "Missing staging directory")
        yield draft
        # If the input changed, still identify our unchanged temporary copies for cleanup.
        try:
            check_source()
        finally:
            initial = _seal(draft, expected)
            if initial[1] == expected and _folder_id(draft) == stage_id:
                sealed = initial
        need(sealed is not None, "Staged content changed during validation")
        if os.name == "nt":
            for attempt, delay in enumerate((0.1, 0.25, 0.5, None)):
                if attempt:
                    check_source()
                    need(_seal(draft, expected) == sealed, "Staged files changed before publish")
                need(_folder_id(target) is None, "Output appeared; verify, do not overwrite: " + str(target))
                try:
                    draft.rename(target)
                    sealed = None
                    break
                except OSError as error:
                    try:
                        arrived, waiting = _folder_id(target), _folder_id(draft)
                    except OSError as probe:
                        raise OSError("Publish state unknown; verify, do not overwrite: " + str(target)) from probe
                    if arrived is not None or waiting != stage_id:
                        # Read back only our own directory, never a competing target.
                        state = "Publish state uncertain"
                        if arrived == stage_id and waiting is None:
                            try:
                                if _seal(target, expected)[1] == expected:
                                    state = "Target bytes match after a lost acknowledgement"
                            except (ValueError, OSError):
                                pass
                        raise FileExistsError(state + "; verify, do not overwrite: " + str(target)) from error
                    if delay is None or getattr(error, "winerror", None) not in (5, 32):
                        raise
                    time.sleep(delay)
        else:
            # POSIX rename may replace an existing empty directory. Preserve exclusive creation.
            target.mkdir()
            for src in draft.iterdir():
                with (target / src.name).open("xb") as out, src.open("rb") as inp:
                    shutil.copyfileobj(inp, out)
    finally:
        _cleanup(scratch, owner, draft, sealed)


def build(doc, plan, out, source=None, reference=None, bind=False, audit=False):
    need(not out.exists(), "Choose a new output folder")
    need(doc.suffix.lower() == ".docx", "DOCX input required")
    need(plan.get("schema") == "review-plan/1", "Expected review-plan/1")
    need(not (audit and bind), "Choose audit or bind")
    need(plan.get("review_only", False) is audit, "Use audit for a review_only plan")
    title = clean(plan["title"], "title")
    version = clean(plan["version"], "version")
    stem = title + "_" + version
    need(
        not re.search(r'[\\/:*?"<>|]', stem)
        and stem == stem.strip()
        and not stem.endswith(".")
        and len(stem) <= 125,
        "Unsafe file name",
    )
    raw = doc.read_bytes()
    original = snapshot_bytes(raw)
    need(
        original["hash"] == plan["input_sha256"],
        "Wrong input version. Inspect saved DOCX again.",
    )
    author = clean(plan.get("author", "文档校审"), "author")
    existing = {}
    for cid, c in original["comments"].items():
        if c["code"] and not c["parent"] and "｜" in c["text"]:
            existing.setdefault(c["code"], []).append(cid)
    seen = set()
    spans = {}
    changes = []
    media = Pages(source, reference)
    try:
        for seq, x in enumerate(plan["changes"], 1):
            code = x["code"]
            need(
                re.fullmatch(r"R\d{3,5}", code) and code not in seen,
                "Invalid or duplicate code " + code,
            )
            seen.add(code)
            reason = clean(x["reason"], "reason")
            basis = clean(x["basis"], "basis")
            need("｜" not in basis, "Reserved delimiter")
            caption = clean(x["title"], "change title")
            ev = [media.cite(v) for v in x.get("evidence", [])]
            labels = list(dict.fromkeys(r["label"] for r in ev))
            if x.get("reference_page") is not None:
                media.image("a", x["reference_page"])
            i = x["paragraph"]
            need(type(i) == int and 1 <= i <= len(original["body"]), code + " paragraph not found")
            old = x["old"]
            if audit:
                need(not x.get("existing") and "new" not in x, code + " audit uses suggestion only")
                new = clean(x["suggestion"], code + " suggestion")
            else:
                need("suggestion" not in x, code + " use audit for suggestions")
                new = x["new"]
            need(isinstance(old, str) and isinstance(new, str), code + " invalid text")
            q = original["body"][i - 1]
            item = {
                "code": code,
                "paragraph": i,
                "title": caption,
                "basis": basis,
                "reason": reason,
                "old": old,
                "new": new,
                "evidence": ev,
            }
            if x.get("reference_page"):
                item["reference_page"] = x["reference_page"]
            if bind or x.get("existing") is True:
                need(
                    len(existing.get(code, [])) == 1, code + " missing or duplicate native comment"
                )
                cid = existing[code][0]
                ctx = original["context"].get(cid, {})
                need(
                    ctx.get("story") == "word/document.xml" and i in ctx["nums"],
                    code + " wrong native anchor",
                )
                need(
                    old == q["b"] and new == q["a"],
                    code + " bind must describe both full paragraph projections",
                )
                item.update(comment=original["comments"][cid]["text"], existing=True)
            else:
                need(code not in existing, code + " already used")
                if audit:
                    need(old.strip() and old in q["a"], code + " check the current visible text")
                else:
                    clean(old, code + " old")
                if new:
                    clean(new, code + " new")
                lo = q["a"].find(old)
                need(
                    lo >= 0 and q["a"].find(old, lo + 1) < 0,
                    code + " missing or repeated target in paragraph",
                )
                hi = lo + len(old)
                intervals = spans.setdefault(i, [])
                need(all(hi <= a or lo >= b for a, b in intervals), code + " overlapping targets")
                intervals.append((lo, hi))
                note = code + " " + basis + "｜" + reason
                if audit and new not in reason:
                    note += " " + new
                if labels:
                    note += "（" + media.names["s"] + "，" + "、".join(labels) + "）"
                item.update(start=lo, comment=note, existing=False)
            changes.append(item)
        need(changes, "No changes")
        edits = [x for x in changes if not x["existing"]]
        result = make_doc(raw, edits, author, audit=audit) if edits else raw
        packet = {
            "schema": "review-bridge/1",
            "title": title,
            "version": version,
            "trackedName": stem + ".docx",
            "hashes": {"input": original["hash"], "tracked": sha(result), "pdfs": media.hashes},
            "pdf_names": media.names,
            "changes": changes,
        }
        if audit:
            packet.update(reviewOnly=True, originalName=doc.name)
        packet["id"] = identity(packet)
        page = html(packet, media)
        packet["html_sha256"] = sha(page)
    finally:
        media.close()

    def unchanged():
        _check_inputs(doc, source, reference, packet["hashes"])

    expected = {packet["trackedName"]: packet["hashes"]["tracked"],
                stem + "_交互审阅.html": packet["html_sha256"]}
    with staged(out, unchanged, expected) as tmp:
        (tmp / packet["trackedName"]).write_bytes(result)
        (tmp / (stem + "_交互审阅.html")).write_bytes(page)
        save(tmp / "review.json", packet)
        expected["review.json"] = _digest(tmp / "review.json")
        stats = check(tmp)
    return stats


def indexed(folder, *, index_bytes=None):
    d = load(folder / "review.json") if index_bytes is None else json.loads(index_bytes.decode("utf-8-sig"))
    need(d["schema"] == "review-bridge/1" and d["id"] == identity(d), "Index content changed")
    name = d["trackedName"]
    need(
        name == Path(name).name
        and not re.search(r"[:/\\]", name)
        and name.lower().endswith(".docx"),
        "Invalid name",
    )
    doc = folder / name
    page = folder / (doc.stem + "_交互审阅.html")
    return d, doc, page


def opened(folder):
    d, doc, page = indexed(folder)
    need(
        sha(doc.read_bytes()) == d["hashes"]["tracked"],
        "Baseline changed. Use the original issue folder.",
    )
    need(sha(page.read_bytes()) == d["html_sha256"], "HTML mismatch")
    return d, doc, page


def stamp(*paths):
    # Same bytes were authenticated at read time. Detect a save or replacement during parsing.
    return tuple((s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns)
                 for s in (p.stat() for p in paths))


def checked_pair(d, doc, page):
    before = stamp(doc, page)
    snap = snapshot(doc)
    need(snap["hash"] == d["hashes"]["tracked"], "Baseline changed. Use the original issue folder.")
    links = verify_page(page, d, snap)
    need(stamp(doc, page) == before, "Document or HTML changed during validation")
    return {
        "id": d["id"],
        "changes": len(d["changes"]),
        "links": links,
        "docx": doc.name,
        "html": page.name,
    }


def check(folder):
    before = stamp(folder / "review.json")
    result = checked_pair(*indexed(folder))
    need(stamp(folder / "review.json") == before, "Index changed during validation")
    return result


def receive(doc, page=None, target=None):
    page = page or doc.with_name(doc.stem + "_交互审阅.html")
    before = stamp(doc, page)
    db, images = read_page(page)
    rows = validate_pair(snapshot(doc), doc.name, db, images)
    need(stamp(doc, page) == before, "Document or HTML changed during validation")
    result = dict(id=db["id"], docx=doc.name, html=page.name,
                  mode="audit" if db.get("reviewOnly") else "comparison",
                  changes=len(rows), links=sum(len(r["evidence"]) for r in rows))
    if target:
        save(target, dict(result, evidence_names=db["evidenceNames"], items=rows))
    return result


def collect(folder, returned, target):
    d, base, _ = opened(folder)
    meta = {
        "hashes": d["hashes"],
        "groups": [
            {
                "code": e["code"],
                "comment": e["comment"],
                "pages": [c["page"] for c in e["evidence"]],
            }
            for e in d["changes"]
        ],
    }
    result = analyze(returned, base, meta)
    result.update(schema="review-feedback/1", review_id=d["id"])
    save(target, result)
    return {"id": d["id"], "stats": result["统计"], "status": result["配对情况"]}


def handoff(folder, target, *, inputs=None):
    index = folder / "review.json"
    identity_before = stamp(index)
    index_bytes = index.read_bytes()
    index_hash = sha(index_bytes)
    d, doc, page = indexed(folder, index_bytes=index_bytes)
    before = stamp(doc, page)
    expected = {doc.name: d["hashes"]["tracked"], page.name: d["html_sha256"]}

    def unchanged():
        if inputs is not None:
            _check_inputs(*inputs, d["hashes"])
        need(stamp(index) == identity_before and stamp(doc, page) == before
             and _digest(index) == index_hash and all(_digest(p) == expected[p.name] for p in (doc, page)),
             "Source changed during handoff")

    with staged(target, unchanged, expected) as tmp:
        for src in (doc, page):
            shutil.copyfile(src, tmp / src.name)
        return checked_pair(d, tmp / doc.name, tmp / page.name)


def paired(base, page, returned, target):
    """Support an unchanged outgoing DOCX and its offline companion without a manifest."""
    with page.open("r", encoding="utf-8-sig") as stream:
        parts = []
        total = 0
        for line in stream:
            if "const media=" in line:
                break
            parts.append(line)
            total += len(line)
            if total > 64 * 1024 * 1024:
                raise ValueError("Index too large")
        text = "".join(parts)
    need('const db={"trackedName"' in text, "Unsupported HTML")
    db = json.loads(text.split("const db=", 1)[1].rstrip().removesuffix(";"))
    need(re.fullmatch(r"[0-9a-f]{64}", db["id"]) and db["groups"], "Invalid index")
    need(len({g["code"] for g in db["groups"]}) == len(db["groups"]), "Duplicate codes")
    for g in db["groups"]:
        need(
            re.fullmatch(r"R\d{3,5}", g["code"])
            and isinstance(g["pages"], list)
            and all(type(n) == int and n >= 0 for n in g["pages"]),
            "Invalid page mapping",
        )
        if db.get("format") == "review-bridge/1":
            g["pages"] = [n + 1 for n in g["pages"]]
    result = analyze(returned, base, db)
    result.update(
        schema="review-feedback/1",
        review_id=db["id"],
        page_kind="pdf" if db.get("format") == "review-bridge/1" else "legacy_label",
    )
    save(target, result)
    return {"id": db["id"], "stats": result["统计"], "status": result["配对情况"]}


def export_markdown(folder, target):
    d, _, _ = opened(folder)
    from html import escape

    def safe(s):
        return re.sub(r"([\\\x60*_{}\[\]()#+.!|~>$-])", r"\\\1", escape(str(s))).replace("\n", " ")

    out = [
        "# " + safe(d["title"]) + " · " + safe(d["version"]),
        "",
        "请在同版文档中回复批注或修改正文。以下是出稿时的对照。",
        "",
    ]
    for e in d["changes"]:
        out += [
            "## " + e["code"] + "　" + safe(e["title"]),
            "",
            "- 原文　" + safe(e["old"] or "（无）"),
            "- 改文　" + safe(e["new"] or "（删除）"),
            "- 依据　" + safe(e["basis"]),
            "- 原因　" + safe(e["reason"]),
        ]
        out += ["- " + safe(r["label"]) + "　" + safe(r["quote"]) for r in e["evidence"]]
        out.append("")
    with target.open("x", encoding="utf8") as f:
        f.write("\n".join(out))
    return {"review_id": d["id"], "changes": len(d["changes"])}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    for name, fields in [
        ("inspect", ["docx", "out"]),
        ("receive", ["docx"]),
        ("build", ["docx", "plan", "out"]),
        ("audit", ["docx", "plan", "out"]),
        ("bind", ["docx", "plan", "out"]),
        ("verify", ["folder"]),
        ("handoff", ["folder", "out"]),
        ("markdown", ["folder", "out"]),
        ("collect-pair", ["base", "html", "returned", "out"]),
        ("collect", ["folder", "returned", "out"]),
    ]:
        q = sub.add_parser(name)
        for field in fields:
            q.add_argument(field, type=Path)
        if name in ("build", "bind", "audit"):
            q.add_argument("--source", type=Path)
            q.add_argument("--reference", type=Path)
            q.add_argument("--pair-only", action="store_true")
        if name == "receive":
            q.add_argument("--html", type=Path)
            q.add_argument("--out", type=Path)
    a = p.parse_args()
    if a.cmd == "receive":
        return receive(a.docx, a.html, a.out)
    if a.cmd == "inspect":
        return inspect_file(a.docx, a.out)
    if a.cmd == "handoff":
        return handoff(a.folder, a.out)
    if a.cmd == "verify":
        return check(a.folder)
    if a.cmd == "collect-pair":
        return paired(a.base, a.html, a.returned, a.out)
    if a.cmd == "markdown":
        return export_markdown(a.folder, a.out)
    if a.cmd == "collect":
        return collect(a.folder, a.returned, a.out)
    if a.pair_only:
        need(not a.out.exists(), "Choose a new output folder")
        tmp = Path(tempfile.mkdtemp(prefix="review-bridge-"))
        owner, internal, sealed = _folder_id(tmp), tmp / "issue", None
        try:
            info = build(a.docx, load(a.plan), internal, a.source, a.reference, a.cmd=="bind", a.cmd=="audit")
            sealed = _seal(internal, (info["docx"], info["html"], "review.json"))
            return handoff(internal, a.out, inputs=(a.docx, a.source, a.reference))
        finally:
            _cleanup(tmp, owner, internal, sealed)
    return build(a.docx, load(a.plan), a.out, a.source, a.reference, a.cmd=="bind", a.cmd=="audit")


if __name__ == "__main__":
    try:
        print(json.dumps(main(), ensure_ascii=False))
    except (OSError, ValueError, KeyError, IndexError, TypeError, AttributeError, ImportError) as e:
        print("review: " + str(e), file=sys.stderr)
        sys.exit(2)
