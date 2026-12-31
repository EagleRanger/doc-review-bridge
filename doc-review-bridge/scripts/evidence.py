"""Find real source lines and embed only the referenced pages in local HTML."""

import base64
import difflib
import json
from pathlib import Path

from document import need
from native import norm, sha


def compact(x):
    return (
        json.dumps(x, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
        .replace("<", r"\u003c")
        .replace(">", r"\u003e")
        .replace("&", r"\u0026")
        .replace("const media=", r"const media\u003d")
    )


class Pages:
    def __init__(self, source=None, reference=None):
        self.docs = {}
        self.labels = {}
        self.names = {}
        self.hashes = {}
        self.images = {"s": [""], "a": [""], "b": [""], "x": {}}
        for key, file in [("s", source), ("a", reference)]:
            if not file:
                continue
            import pymupdf as pdf

            data = file.read_bytes()
            self.hashes[key] = sha(data)
            doc = pdf.open(stream=data, filetype="pdf")
            need(not doc.needs_pass and len(doc) > 0, "Expected readable, unencrypted PDF")
            self.docs[key] = doc
            self.names[key] = file.name
            self.images[key] = [""] * (1 + len(doc))

    def image(self, key, page):
        d = self.docs.get(key)
        need(
            d and type(page) == int and 1 <= page <= len(d),
            "A cited PDF or its physical page is missing: " + str(page),
        )
        p = d[page - 1]
        if not self.images[key][page]:
            import pymupdf as pdf

            scale = min(2, 1700 / max(p.rect.width, p.rect.height))
            pic = p.get_pixmap(matrix=pdf.Matrix(scale, scale), alpha=False, annots=False)
            self.images[key][page] = (
                "data:image/png;base64," + base64.b64encode(pic.tobytes("png")).decode()
            )
        return p

    def cite(self, ref):
        n = ref["page"]
        p = self.image("s", n)
        label = ref.get("label", "PDF 第 " + str(n) + " 页")
        need(
            isinstance(label, str)
            and bool(label.strip())
            and self.labels.setdefault(n, label) == label,
            "Inconsistent page label",
        )
        quote = ref.get("quote", "")
        target = norm(quote)
        boxes = ref.get("boxes")
        if boxes is not None:
            need(
                ref.get("verified") is True and target and isinstance(boxes, list) and boxes,
                "Manual boxes require verified=true and a transcription",
            )
            for b in boxes:
                need(
                    isinstance(b, list)
                    and len(b) == 4
                    and all(type(v) in (float, int) and 0 <= v <= 1 for v in b)
                    and b[0] < b[2]
                    and b[1] < b[3],
                    "Invalid normalized rectangle",
                )
        else:
            need(target, "Supply exact quote on each cited page")
            import pymupdf as pdf

            chars = []
            line = 0
            for block in p.get_text("rawdict", flags=pdf.TEXTFLAGS_TEXT)["blocks"]:
                for l in block.get("lines", []):
                    line += 1
                    for span in l["spans"]:
                        for ch in span["chars"]:
                            for c in ch["c"]:
                                if not c.isspace():
                                    chars.append((c, line, ch["bbox"]))
            text = "".join(x[0] for x in chars)
            at = text.find(target)
            need(
                at >= 0 and text.find(target, at + 1) < 0,
                "Quote missing or ambiguous on PDF page "
                + str(n)
                + ". Use a longer quote, or check the page and provide verified boxes.",
            )
            lines = {}
            for _, k, r in chars[at : at + len(target)]:
                box = pdf.Rect(r) * p.rotation_matrix
                if k in lines:
                    lines[k] |= box
                else:
                    lines[k] = box
            boxes = []
            for box in lines.values():
                box &= p.rect
                need(not box.is_empty, "Off-page text")
                boxes.append(
                    [
                        round(v, 7)
                        for v in (
                            box.x0 / p.rect.width,
                            box.y0 / p.rect.height,
                            box.x1 / p.rect.width,
                            box.y1 / p.rect.height,
                        )
                    ]
                )
        return {
            "page": n,
            "label": label,
            "quote": quote,
            "boxes": boxes,
            "method": "manual" if "boxes" in ref else "text",
        }

    def close(self):
        for d in self.docs.values():
            d.close()


def pair(old, new):
    a = []
    b = []
    for kind, x, y, u, v in difflib.SequenceMatcher(None, old, new, autojunk=False).get_opcodes():
        if y > x:
            a.append([old[x:y], int(kind != "equal")])
        if v > u:
            b.append([new[u:v], int(kind != "equal")])
    return a, b


def html(packet, media):
    db = {
        "trackedName": packet["trackedName"],
        "projectTitle": packet["title"],
        "versionName": packet["version"],
        "format": "review-bridge/1",
        "id": packet["id"],
        "groups": [],
        "blocks": [],
        "pageLabels": media.labels,
        "evidenceNames": media.names,
        "hashes": packet["hashes"],
    }
    if packet.get("reviewOnly"):
        db.update(reviewOnly=True, originalName=packet["originalName"])
    for j, e in enumerate(packet["changes"], 1):
        code = e["code"]
        i = e["paragraph"]
        a = e.get("reference_page", 0)
        if db.get("reviewOnly"):
            left, right = [[e["old"], 0]], [[e["new"], 0]]
        else:
            left, right = pair(e["old"], e["new"])
        g = {
            "code": code,
            "comment": e["comment"],
            "name": e["title"],
            "cat": e["basis"] + ("　·　仅建议，正文未改" if db.get("reviewOnly") else ""),
            "txt": e["reason"],
            "pg": 0,
            "ch": 0,
            "units": [{"i": i, "j": j, "a": a, "b": 0, "key": code + ".1"}],
            "pairs": [[i, left, right, ""]],
            "focus": {},
            "boxes": {},
            "pages": [],
            "explanation": [],
            "nativeRows": {},
        }
        if a and norm(e["old"]):
            text = norm(media.image("a", a).get_text("text"))
            if norm(e["old"]) in text:
                g["nativeReference"] = True
        for r in e["evidence"]:
            # Legacy transport uses physical PDF position minus one. Public JSON uses one-based page.
            k = r["page"] - 1
            if k not in g["pages"]:
                g["pages"].append(k)
            if r.get("method") == "text":
                g["nativeRows"].setdefault(r["page"], []).append(len(g["explanation"]))
            g["explanation"].append([r["label"], r["quote"]])
            g["boxes"].setdefault(k, []).extend(r["boxes"])
            g["focus"].setdefault(k, []).extend([[b[1] * 841.9, b[3] * 841.9] for b in r["boxes"]])
        db["groups"].append(g)
        db["blocks"].append(
            {
                "key": "O" + str(j),
                "k": "p",
                "c": code,
                "i": i,
                "a": a,
                "b": 0,
                "l": e["old"],
                "r": e["new"],
            }
        )
    payload = (
        "const db="
        + compact(db)
        + ";\nconst media={"
        + "".join(k + ":" + compact(media.images[k]) + ",\n" for k in ("a", "b", "s", "x"))
        + "};"
    )
    template = (Path(__file__).resolve().parents[1] / "assets/viewer.html").read_text("utf8")
    need(template.count("/*PACKET*/") == 1, "Unknown template")
    return template.replace("/*PACKET*/", payload).encode("utf8")


def read_page(path, expected=None):
    """Read the JSON data only. The supplied HTML is never evaluated."""
    raw = path.read_bytes()
    if expected is not None:
        need(sha(raw) == expected, "HTML mismatch")
    raw = raw.decode("utf8").replace("\r\n", "\n").replace("\r", "\n")
    db = json.loads(raw.split("const db=", 1)[1].split(";\nconst media=", 1)[0])
    sections = raw.split(";\nconst media={", 1)[1].splitlines()[:4]
    imgs = {t[0]: json.loads(t[2:-1]) for t in sections}
    return db, imgs


def validate_pair(snap, name, db, imgs):
    import re
    need(db.get("format") == "review-bridge/1", "Use the original viewer for legacy data")
    need(db.get("trackedName") == name and db["hashes"]["tracked"] == snap["hash"],
         "文档名或版本不符。已编辑的回传件请用 collect-pair 对照原交付件。")
    need(re.fullmatch(r"[0-9a-f]{64}", db["id"]), "Invalid review ID")
    groups, blocks = db["groups"], db["blocks"]
    need(len(groups) == len(blocks) > 0, "Missing blocks")
    seen, rows = set(), []
    by_code = {}
    for cid, comment in snap["comments"].items():
        by_code.setdefault(comment["code"], []).append(cid)
    for key in ("a", "b", "s"):
        need(isinstance(imgs[key], list) and all(
            not pic or (isinstance(pic, str) and
            pic.startswith(("data:image/png;base64,", "data:image/jpeg;base64,", "data:image/webp;base64,")))
            for pic in imgs[key]), "Invalid embedded media")
    for j, (g, b) in enumerate(zip(groups, blocks), 1):
        code = g["code"]
        need(re.fullmatch(r"R\d{3,5}", code) and code not in seen, "Invalid or repeated number")
        seen.add(code)
        need(len(g["pairs"]) == len(g["units"]) == 1, code + " 定位和对照内容必须一一配对")
        i, left, right, pic = g["pairs"][0]
        u = g["units"][0]
        need(type(i) is int and 1 <= i <= len(snap["body"])
             and u["key"] == code + ".1" and b["c"] == code and b["i"] == i == u["i"]
             and b["a"] == u["a"] and not pic, code + " 段落索引错误")
        need(isinstance(left, list) and isinstance(right, list)
             and all(isinstance(v, list) and len(v)==2 and isinstance(v[0], str)
                     and v[1] in (0,1) for v in left + right), code + " 对照内容格式有误")
        need(b["l"] == "".join(v[0] for v in left) and b["r"] == "".join(v[0] for v in right),
             code + " 对照段文字不一致")
        matched = by_code.get(code, [])
        need(len(matched)==1 and snap["comments"][matched[0]]["text"]==g["comment"]
             and snap["context"].get(matched[0],{}).get("story") == "word/document.xml"
             and i in snap["context"][matched[0]]["nums"], code + " 批注未匹配")
        if db.get("reviewOnly"):
            need(b["l"] and b["l"] in snap["body"][i-1]["a"], code + " 当前原文不一致")
        a = u["a"]
        need(type(a) is int and 0 <= a < len(imgs["a"]) and (not a or imgs["a"][a]),
             code + " 参考页缺失")
        evidence = []
        for k in g["pages"]:
            need(type(k) is int and 0 <= k < len(imgs["s"])-1 and imgs["s"][k+1],
                 code + " 缺少依据页")
            focus = g["focus"].get(str(k), [])
            boxes = g["boxes"].get(str(k), [])
            need(len(focus) == len(boxes) > 0
                 and all(0 <= lo < hi <= 842 for lo, hi in focus)
                 and all(0 <= x < r <= 1 and 0 <= y < t <= 1 for x,y,r,t in boxes),
                 code + " 缺少有效高亮")
            label = db["pageLabels"][str(k+1)]
            quotes = [q for lab,q in g["explanation"] if lab == label and q]
            need(quotes, code + " 缺少引文")
            evidence.append(dict(page=k+1,label=label,quotes=quotes))
        reason = g["txt"]
        if db.get("reviewOnly") and b["r"] and reason.endswith(b["r"]) and b["r"] != reason:
            reason = reason[:-len(b["r"])]
        row = dict(code=code, paragraph=i, title=g["name"], basis=g["cat"],
                   reason=reason, old=b["l"], evidence=evidence, reference_page=a or None)
        row["suggestion" if db.get("reviewOnly") else "new"] = b["r"]
        rows.append(row)
    return rows


def verify_page(path, packet, snap=None):
    db, imgs = read_page(path, packet["html_sha256"])
    if snap is not None:
        validate_pair(snap, packet["trackedName"], db, imgs)
    need(db["id"] == packet["id"] and len(db["groups"]) == len(packet["changes"]), "Wrong HTML")
    need(db["trackedName"] == packet["trackedName"], "Companion filename mismatch")
    need(bool(db.get("reviewOnly")) == bool(packet.get("reviewOnly")), "Review mode mismatch")
    need(len(db["blocks"]) == len(db["groups"]) > 0, "Missing text blocks")
    for key in ("s", "a"):
        need(db.get("evidenceNames", {}).get(key) == packet.get("pdf_names", {}).get(key),
             "Evidence filename mismatch")
    count = 0
    for j, (g, e, block) in enumerate(zip(db["groups"], packet["changes"], db["blocks"]), 1):
        # Keep the one-unit/one-pair transport used by existing WPS sidebars.
        code, i, a = e["code"], e["paragraph"], e.get("reference_page", 0)
        need(g["units"] == [{"i": i, "j": j, "a": a, "b": 0, "key": code + ".1"}]
             and len(g["pairs"]) == len(g["units"]), code + " missing comparison or target")
        anchor, left, right, picture = g["pairs"][0]
        need(anchor == i == block["i"] and not picture and block["c"] == code
             and block["a"] == a and block["b"] == 0
             and "".join(x[0] for x in left) == e["old"] == block["l"]
             and "".join(x[0] for x in right) == e["new"] == block["r"],
             code + " comparison differs from input")
        need(all(isinstance(v, list) and len(v) == 2 and v[1] in (0, 1) for v in left + right),
             code + " invalid comparison segments")
        if "nativeRows" in g:
            exact = {}
            for index, record in enumerate(e["evidence"]):
                if record.get("method") == "text":
                    exact.setdefault(str(record["page"]), []).append(index)
            need(g["nativeRows"] == exact and g["explanation"] == [[r["label"], r["quote"]] for r in e["evidence"]],
                 code + " source text extraction mismatch")
        need(g["comment"] == e["comment"] and g["code"] == e["code"], "Comment mismatch")
        need(
            g["pages"] == list(dict.fromkeys(r["page"] - 1 for r in e["evidence"])), "Missing page"
        )
        if e.get("reference_page"):
            need(imgs["a"][e["reference_page"]], "Missing reference page")
        for k in g["pages"]:
            rects = g["focus"].get(str(k))
            need(
                imgs["s"][k + 1] and rects and all(0 <= x < y <= 842 for x, y in rects),
                "Missing highlight",
            )
            need(
                g["boxes"][str(k)]
                == [b for r in e["evidence"] if r["page"] == k + 1 for b in r["boxes"]],
                "Highlight mismatch",
            )
            count += 1
    return count
