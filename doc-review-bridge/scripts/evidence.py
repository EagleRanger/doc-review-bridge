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
    for j, e in enumerate(packet["changes"], 1):
        code = e["code"]
        i = e["paragraph"]
        a = e.get("reference_page", 0)
        left, right = pair(e["old"], e["new"])
        g = {
            "code": code,
            "comment": e["comment"],
            "name": e["title"],
            "cat": e["basis"],
            "txt": e["reason"],
            "pg": 0,
            "ch": 0,
            "units": [{"i": i, "j": j, "a": a, "b": 0, "key": code + ".1"}],
            "pairs": [[i, left, right, ""]],
            "focus": {},
            "boxes": {},
            "pages": [],
            "explanation": [],
        }
        for r in e["evidence"]:
            # Legacy transport uses physical PDF position minus one. Public JSON uses one-based page.
            k = r["page"] - 1
            if k not in g["pages"]:
                g["pages"].append(k)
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


def verify_page(path, packet):
    raw = path.read_text("utf8")
    db = json.loads(raw.split("const db=", 1)[1].split(";\nconst media=", 1)[0])
    sections = raw.split(";\nconst media={", 1)[1].splitlines()[:4]
    imgs = {t[0]: json.loads(t[2:-1]) for t in sections}
    need(db["id"] == packet["id"] and len(db["groups"]) == len(packet["changes"]), "Wrong HTML")
    count = 0
    for g, e in zip(db["groups"], packet["changes"]):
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
