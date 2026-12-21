"""Write precise tracked replacements without rebuilding paragraphs."""

from copy import deepcopy
from difflib import SequenceMatcher
from datetime import datetime, timezone
from io import BytesIO
from zipfile import ZIP_DEFLATED, ZipFile

from lxml import etree as ET
from native import W, para, xml

REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/"
CMT = "application/vnd.openxmlformats-officedocument.wordprocessingml.comments+xml"
MAIN = "word/document.xml"
COMM = "word/comments.xml"


def need(ok, why):
    if not ok:
        raise ValueError(why)


def node(tag, **attrs):
    return ET.Element(W + tag, {W + k: str(v) for k, v in attrs.items()})


def eligible(p):
    # Require all modified characters in ordinary text runs, outside fields.
    return not any(
        p.find(".//" + W + k) is not None
        for k in (
            "fldChar",
            "instrText",
            "fldSimple",
            "drawing",
            "object",
            "pict",
            "moveFrom",
            "moveTo",
            "sdt",
            "hyperlink",
        )
    ) and not any(x.tag in {W + "sdt", W + "del", W + "ins"} for x in p.iterancestors())


def sequence(root):
    return [
        p
        for p in root.iter(W + "p")
        if p.find(".//" + W + "p") is None
        and not any(x.tag.endswith("}Fallback") for x in p.iterancestors())
    ]


def words(base, deleted, text, highlight=False):
    r = node("r")
    pr = base.find(W + "rPr")
    if pr is not None:
        r.append(deepcopy(pr))
    if highlight:
        pr = r.find(W + "rPr")
        if pr is None:
            pr = node("rPr")
            r.append(pr)
        for q in list(pr):
            if q.tag == W + "highlight":
                pr.remove(q)
        idx = next(
            (
                i
                for i, q in enumerate(pr)
                if ET.QName(q).localname
                in (
                    "u",
                    "effect",
                    "bdr",
                    "shd",
                    "fitText",
                    "vertAlign",
                    "rtl",
                    "cs",
                    "em",
                    "lang",
                    "eastAsianLayout",
                    "rPrChange",
                )
            ),
            len(pr),
        )
        pr.insert(idx, node("highlight", val="yellow"))
    t = node("delText" if deleted else "t")
    t.text = text
    t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
    r.append(t)
    return r


def make_doc(data, rows, author, *, audit=False):
    raw = BytesIO(data)
    out = BytesIO()
    with ZipFile(raw) as z:
        entries = set(z.namelist())
        need(
            len(entries) == len(z.namelist())
            and not any(
                n.lower().startswith("_xmlsignatures/") or n.lower().endswith("vbaproject.bin")
                for n in entries
            ),
            "No signed, macro or duplicate-part input",
        )
        rel = "word/_rels/document.xml.rels"
        ctype = "[Content_Types].xml"
        root = xml(z.read(MAIN))
        ps = sequence(root)
        need(ps, "Unsupported Word namespace")
        ct = xml(z.read(ctype))
        rels = (
            xml(z.read(rel))
            if rel in entries
            else ET.Element(
                "{http://schemas.openxmlformats.org/package/2006/relationships}Relationships"
            )
        )
        existing = [k for k in rels if k.get("Type") == REL + "comments"]
        need(
            len(existing) <= 1
            and (
                not existing or existing[0].get("Target") in ("comments.xml", "/word/comments.xml")
            ),
            "Nonstandard comment part",
        )
        cm = xml(z.read(COMM)) if COMM in entries else node("comments")
        if not existing:
            keys = {v.get("Id") for v in rels}
            n = 1
            while "rId" + str(n) in keys:
                n += 1
            ET.SubElement(
                rels,
                "{" + ET.QName(rels).namespace + "}Relationship",
                Id="rId" + str(n),
                Type=REL + "comments",
                Target="comments.xml",
            )
        if not any(v.get("PartName") == "/word/comments.xml" for v in ct):
            ET.SubElement(
                ct,
                "{" + ET.QName(ct).namespace + "}Override",
                PartName="/word/comments.xml",
                ContentType=CMT,
            )
        # Track subsequent human changes in the review copy as well.
        settings = "word/settings.xml"
        settings_rels = [e for e in rels if e.get("Type") == REL + "settings"]
        need(
            len(settings_rels) <= 1
            and (
                not settings_rels
                or settings_rels[0].get("Target") in ("settings.xml", "/word/settings.xml")
            ),
            "Nonstandard settings part",
        )
        options = xml(z.read(settings)) if settings in entries else node("settings")
        protection = options.find(W + "documentProtection")
        need(
            protection is None or protection.get(W + "enforcement", "0") in ("false", "0", "off"),
            "Document protected. Use bind after authorized native review.",
        )
        if not settings_rels and not audit:
            keys = {v.get("Id") for v in rels}
            n = 1
            while "rId" + str(n) in keys:
                n += 1
            ET.SubElement(
                rels,
                "{" + ET.QName(rels).namespace + "}Relationship",
                Id="rId" + str(n),
                Type=REL + "settings",
                Target="settings.xml",
            )
        old_ct = xml(z.read(ctype))
        if not audit and not any(v.get("PartName") == "/word/settings.xml" for v in ct):
            ET.SubElement(
                ct,
                "{" + ET.QName(ct).namespace + "}Override",
                PartName="/word/settings.xml",
                ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.settings+xml",
            )
        tracking = options.find(W + "trackRevisions")
        if not audit and tracking is None:
            earlier = {
                "writeProtection",
                "view",
                "zoom",
                "removePersonalInformation",
                "removeDateAndTime",
                "doNotDisplayPageBoundaries",
                "displayBackgroundShape",
                "printPostScriptOverText",
                "printFractionalCharacterWidth",
                "printFormsData",
                "embedTrueTypeFonts",
                "embedSystemFonts",
                "saveSubsetFonts",
                "saveFormsData",
                "mirrorMargins",
                "alignBordersAndEdges",
                "bordersDoNotSurroundHeader",
                "bordersDoNotSurroundFooter",
                "gutterAtTop",
                "hideSpellingErrors",
                "hideGrammaticalErrors",
                "activeWritingStyle",
                "proofState",
                "formsDesign",
                "attachedTemplate",
                "linkStyles",
                "stylePaneFormatFilter",
                "stylePaneSortMethod",
                "documentType",
                "mailMerge",
                "revisionView",
            }
            k = next(
                (
                    i
                    for i, x in enumerate(options)
                    if isinstance(x.tag, str) and ET.QName(x).localname not in earlier
                ),
                len(options),
            )
            tracking = node("trackRevisions")
            options.insert(k, tracking)
        if not audit:
            tracking.set(W + "val", "true")
        counter = max(
            [0]
            + [
                int(e.get(W + "id"))
                for part in (root, cm)
                for e in part.iter()
                if (e.get(W + "id") or "").isdigit()
            ]
        )
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        before = [para(p) for p in ps]
        expected = [p["a"] for p in before]
        for row in sorted(rows, key=lambda v: (v["paragraph"], v["start"]), reverse=True):
            i = row["paragraph"] - 1
            p = ps[i]
            old = row["old"]
            new = row["new"]
            lo = row["start"]
            hi = lo + len(old)

            def fail(msg, code=row["code"]):
                return code + " " + msg

            if audit:
                # A paragraph comment preserves complex content and unresolved revision runs.
                need(not any(v.tag in (W+"del", W+"moveFrom") for v in p.iterancestors()),
                     fail("Deleted paragraph. Choose a visible anchor."))
                need(para(p)["a"][lo:hi] == old, fail("Source changed."))
                counter += 1
                comment = node("comment", id=counter, author=author, date=now)
                cp = node("p")
                cp.append(words(node("r"), False, row["comment"]))
                comment.append(cp)
                cm.append(comment)
                # Do not split runs, fields or a tracked change to attach the note.
                first = int(len(p) > 0 and p[0].tag == W+"pPr")
                p.insert(first, node("commentRangeStart", id=counter))
                p.append(node("commentRangeEnd", id=counter))
                cr = node("r")
                cr.append(node("commentReference", id=counter))
                p.append(cr)
                continue
            need(
                eligible(p),
                fail("Field, drawing or structured content. Use the native editor and bind."),
            )
            runs = []
            pos = 0
            for child in p:
                visible = para(child)["a"]
                if pos < hi and pos + len(visible) > lo:
                    need(
                        child.tag == W + "r"
                        and all(x.tag in (W + "rPr", W + "t") for x in child)
                        and child.find(".//" + W + "rPrChange") is None,
                        fail("Selection overlaps a revision or complex run."),
                    )
                    runs.append((child, visible, pos))
                pos += len(visible)
            need(runs, fail("No editable text"))
            start = p.index(runs[0][0])
            stop = p.index(runs[-1][0]) + 1
            need(
                len(runs) == stop - start, fail("Selection crosses bookmarks, comments or fields.")
            )
            left = runs[0][1][: lo - runs[0][2]]
            right = runs[-1][1][hi - runs[-1][2] :]
            style = runs[0][0]
            parts = []
            if left:
                parts.append(words(style, False, left))
            counter += 1
            cid = counter
            comment = node("comment", id=cid, author=author, date=now)
            cp = node("p")
            cp.append(words(node("r"), False, row["comment"]))
            comment.append(cp)
            cm.append(comment)
            parts.append(node("commentRangeStart", id=cid))
            # Include context in the anchor but mark only changed words. Keep source run styles.
            for kind, x, y, u, v in SequenceMatcher(None, old, new, autojunk=False).get_opcodes():
                begin, finish = lo+x, lo+y
                target = parts
                if kind in ("replace", "delete"):
                    counter += 1
                    target = node("del", id=counter, author=author, date=now)
                    parts.append(target)
                if finish > begin:
                    for run, text, at in runs:
                        a, b = max(begin, at), min(finish, at + len(text))
                        if b > a:
                            target.append(words(run, kind != "equal", text[a-at:b-at]))
                if kind in ("insert", "replace"):
                    counter += 1
                    added = node("ins", id=counter, author=author, date=now)
                    point = begin-1 if kind == "insert" and begin > lo else begin
                    fmt = next((r for r,t,at in runs if at <= point < at+len(t)), style)
                    added.append(words(fmt, False, new[u:v], True))
                    parts.append(added)
            parts.append(node("commentRangeEnd", id=cid))
            cr = node("r")
            cr.append(node("commentReference", id=cid))
            parts.append(cr)
            if right:
                parts.append(words(runs[-1][0], False, right))
            p[start:stop] = parts
            expected[i] = expected[i][:lo] + new + expected[i][hi:]
        for i, p in enumerate(ps):
            r = para(p)
            need(
                r["a"] == expected[i] and r["b"] == before[i]["b"],
                f"Projection mismatch in {i + 1}",
            )
        updates = {MAIN: root, COMM: cm}
        if not audit:
            updates[settings] = options
        if not existing or (not audit and not settings_rels):
            updates[rel] = rels
        if ET.tostring(ct) != ET.tostring(old_ct):
            updates[ctype] = ct
        with ZipFile(out, "w", ZIP_DEFLATED) as dest:
            for n in z.namelist():
                if n not in updates:
                    dest.writestr(n, z.read(n))
            for n, r in updates.items():
                dest.writestr(
                    n, ET.tostring(r, encoding="UTF-8", xml_declaration=True, standalone=True)
                )
    return out.getvalue()
