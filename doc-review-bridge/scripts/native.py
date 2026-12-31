"""Offline DOCX snapshot, comment threads and text projections."""

import collections
import difflib
import hashlib
import io
import re
import zipfile

from lxml import etree as E

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
W14 = "{http://schemas.microsoft.com/office/word/2010/wordml}"
W15 = "{http://schemas.microsoft.com/office/word/2012/wordml}"


def xml(raw):
    return E.fromstring(raw, E.XMLParser(resolve_entities=False, no_network=True))


def key(t):
    m = re.search(r"(R\d{3,5})(?=\s+[^｜\n]{1,15}｜(?:F1段|新增))", t, re.IGNORECASE) or re.match(
        r"^\s*(R\d{3,5})(?=\s|｜|[·:：])", t, re.IGNORECASE
    )
    return m.group(1).upper() if m else ""


def norm(t):
    return re.sub(r"\s+", "", t or "")


def sha(b):
    return hashlib.sha256(b).hexdigest()


def story(z, n):
    a = xml(z.read(n))
    out = []
    for q in a.iter(W + "p"):
        if q.find(".//" + W + "p") is not None or any(
            e.tag.endswith("}Fallback") for e in q.iterancestors()
        ):
            continue
        out.append(q)
    return out


def para(q):
    a = []
    b = []
    tags = []
    start = {}
    end = {}
    width = 0
    for n in q.iter():
        if n.tag in [W + "commentRangeStart", W + "commentRangeEnd", W + "commentReference"]:
            ident = n.get(W + "id")
            tags.append(ident)
            if n.tag == W + "commentRangeStart":
                start[ident] = width
            if n.tag == W + "commentRangeEnd":
                end[ident] = width
        if n.tag not in (W + "t", W + "delText", W + "tab", W + "br", W + "cr"):
            continue
        anc = {x.tag for x in n.iterancestors()}
        if W + "pPr" in anc:
            continue
        t = (
            (n.text or "")
            if n.tag in (W + "t", W + "delText")
            else ("\t" if n.tag == W + "tab" else "\n")
        )
        if n.tag != W + "delText" and not anc.intersection({W + "del", W + "moveFrom"}):
            a.append(t)
            width += len(t)
        if not anc.intersection({W + "ins", W + "moveTo"}):
            b.append(t)
    return {
        "a": "".join(a),
        "b": "".join(b),
        "ids": list(dict.fromkeys(tags)),
        "start": start,
        "end": end,
    }


def snapshot(file):
    return snapshot_bytes(file.read_bytes())


def snapshot_bytes(data):
    if not zipfile.is_zipfile(io.BytesIO(data)):
        raise ValueError("需要已保存的 DOCX，文件不能加密")
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        nms = set(z.namelist())
        if (
            len(nms) != len(z.namelist())
            or "word/document.xml" not in nms
            or sum(e.file_size for e in z.infolist()) > 512 * 1024**2
        ):
            raise ValueError("Invalid DOCX package or too large")
        if any(i.lower().endswith("vbaproject.bin") for i in nms):
            raise ValueError("Macro-enabled input is unsupported")
        ext = {}
        if "word/commentsExtended.xml" in nms:
            for e in xml(z.read("word/commentsExtended.xml")):
                ext[e.get(W15 + "paraId")] = (
                    e.get(W15 + "paraIdParent"),
                    e.get(W15 + "done") in ("1", "true"),
                )
        com = {}
        bypara = {}
        contexts = {}
        if "word/comments.xml" in nms:
            for c in xml(z.read("word/comments.xml")):
                if c.tag != W + "comment":
                    continue
                i = c.get(W + "id")
                if i is None or i in com:
                    raise ValueError("Missing or repeated native comment ID")
                ps = list(c.iter(W + "p"))
                t = "\n".join(para(p)["a"] for p in ps).strip()
                pids = [p.get(W14 + "paraId") for p in ps if p.get(W14 + "paraId")]
                for pid in pids:
                    bypara[pid] = i
                parent, done = next((ext[k] for k in reversed(pids) if k in ext), (None, False))
                com[i] = {
                    "text": t,
                    "code": key(t),
                    "author": c.get(W + "author", ""),
                    "date": c.get(W + "date", ""),
                    "parent": parent,
                    "done": done,
                }
        for v in com.values():
            v["parent"] = bypara.get(v["parent"])
        body = []
        parts = {}
        for name in sorted(
            n
            for n in nms
            if re.fullmatch(r"word/(?:document|header\d+|footer\d+|footnotes|endnotes)\.xml", n)
        ):
            rows = [para(p) for p in story(z, name)]
            parts[name] = rows
            if name == "word/document.xml":
                body = rows
            active = {}
            for k, p in enumerate(rows, 1):
                for cid in set(p["ids"]) | set(active):
                    if cid not in com:
                        continue
                    a = p["start"].get(cid, 0)
                    b = p["end"].get(cid, len(p["a"]))
                    c = contexts.setdefault(
                        cid, {"story": name, "nums": [], "near": [], "text": []}
                    )
                    if c["story"] != name:
                        raise ValueError("Native comment anchor crosses stories")
                    c["nums"].append(k)
                    c["near"].append(p["a"] or p["b"])
                    if cid in active or cid in p["start"]:
                        c["text"].append(p["a"][a:b])
                    if cid in p["start"]:
                        active[cid] = 1
                    if cid in p["end"]:
                        active.pop(cid, None)
        for cid, c in contexts.items():
            c["text"] = "\n".join(c["text"]).strip()
            c["near"] = "\n".join(c["near"]).strip()
        media = sorted(
            sha(z.read(n)) for n in nms if n.startswith("word/media/") and not n.endswith("/")
        )
        return {
            "hash": sha(data),
            "comments": com,
            "body": body,
            "parts": parts,
            "context": contexts,
            "media": media,
        }


def projection(rows, k):
    return [(n, x[k]) for n, x in enumerate(rows, 1) if x[k]]


def changed(first, current, k):
    b = projection(first, k)
    c = projection(current, k)
    out = []
    for typ, i, j, s, t in difflib.SequenceMatcher(
        None, [x[1] for x in b], [x[1] for x in c], autojunk=False
    ).get_opcodes():
        if typ == "equal":
            continue
        out.append(
            {
                "原段落": [x[0] for x in b[i:j]],
                "回传段落": [x[0] for x in c[s:t]],
                "出稿内容": "\n".join(v for _, v in b[i:j]),
                "回传内容": "\n".join(v for _, v in c[s:t]),
                "回传前后文": [c[s - 1][1][-40:] if s else "", c[t][1][:40] if t < len(c) else ""],
            }
        )
    return out


def analyze(doc, source, META):
    R = {g["code"]: g for g in META["groups"]}
    first = snapshot(source)
    live = snapshot(doc)
    if first["hash"] != META["hashes"]["tracked"]:
        raise ValueError("比对基线已变化。需要出稿时未改动的审阅件。")
    orig = {
        v["code"]: v
        for v in first["comments"].values()
        if v["code"] in R and norm(v["text"]) == norm(R[v["code"]]["comment"])
    }
    if set(orig) != set(R):
        raise ValueError("Index does not match baseline")
    initial = {}
    seen = set()
    appeared = collections.defaultdict(set)
    follow = []
    resolved = []
    modified = []
    for i, c in live["comments"].items():
        k = c["code"]
        if k not in orig or c["parent"] or k in seen:
            continue
        std = orig[k]
        x = norm(c["text"])
        y = norm(std["text"])
        if x != y and not (
            c["author"] == std["author"]
            or y in x
            or (
                x[:18] == y[:18]
                and difflib.SequenceMatcher(None, x, y, autojunk=False).ratio() > 0.55
            )
        ):
            continue
        seen.add(k)
        initial[i] = k
        if c["done"]:
            resolved.append(k)
        if x != y:
            more = c["text"].replace(std["text"], "", 1).strip() if std["text"] in c["text"] else ""
            modified.append(
                {
                    "编号": k,
                    "改前依据": std["text"],
                    "改后原文": c["text"],
                    "附加意见": more,
                    "需逐字核对": not bool(more) or not c["text"].startswith(std["text"]),
                    "已解决": c["done"],
                }
            )
        a = live["context"].get(i, {})
        for n in a.get("nums", []):
            appeared[(a["story"], n)].add(k)
    for i, c in live["comments"].items():
        if i in initial:
            continue
        parent = c["parent"]
        checked = {i}
        chain = []
        while parent and parent not in checked and parent in live["comments"]:
            checked.add(parent)
            chain.append(parent)
            parent = live["comments"][parent]["parent"]
        a = live["context"].get(i, {})
        cand = set().union(*(appeared.get((a.get("story"), v), set()) for v in a.get("nums", [])))
        links = [initial[n] for n in chain if n in initial]
        reason = (
            "回复链"
            if links
            else "同段唯一依据"
            if len(cand) == 1
            else "同段多项，人工定位"
            if cand
            else "按原文定位"
        )
        if not links:
            links = sorted(cand)
        follow.append(
            {
                "批注ID": i,
                "原生文字": c["text"],
                "作者": c["author"],
                "时间": c["date"],
                "已解决": c["done"],
                "关联": links,
                "匹配方式": reason,
                "上级非依据批注": [live["comments"][v]["text"] for v in chain if v not in initial],
                "所在文件": a.get("story", ""),
                "段落": a.get("nums", []),
                "选中文字": a.get("text", ""),
                "段落上下文": a.get("near", ""),
                "原引用": [R[k]["pages"] for k in links],
            }
        )
    diff = changed(first["body"], live["body"], "a")
    back = changed(first["body"], live["body"], "b")
    report = {
        "回传文档": doc.name,
        "原件校验": first["hash"],
        "当前校验": live["hash"],
        "统计": {
            "匹配依据": len(seen),
            "批注及回复": len(follow),
            "依据批注被编辑": len(modified),
            "原依据缺失": len(orig) - len(seen),
            "正文显示差异区": len(diff),
            "修订原文差异区": len(back),
        },
        "新增批注与回复": follow,
        "依据批注内的修改": modified,
        "已解决的依据": resolved,
        "原依据缺失或改名": sorted(set(R) - seen),
        "正文显示差异": diff,
        "还原修订后差异": back,
        "图像资源变化": first["media"] != live["media"],
        "说明": "保留回传件。按新增批注、回复及已有手改逐条核对。缺失、已解决、同段关联和修订状态均不能单独推定接受或拒绝。图表、版式、直接接受或拒绝须结合原生稿核实。",
    }
    # Existing human feedback must not be counted as new on the next round.
    prior = collections.Counter(
        (c["author"], c["date"], c["text"])
        for c in first["comments"].values()
        if c["code"] not in orig or c["parent"] or c["text"] != orig[c["code"]]["text"]
    )
    additional = []
    kept = []
    for row in follow:
        sig = row["作者"], row["时间"], row["原生文字"]
        if prior[sig]:
            prior[sig] -= 1
            kept.append(row)
        else:
            additional.append(row)
    report["新增批注与回复"] = additional
    report["统计"].update(
        {
            "批注及回复": len(additional),
            "保留旧意见": len(kept),
            "旧意见缺失或变化": sum(prior.values()),
        }
    )
    report["其他区域变化"] = {}
    for name in sorted((first["parts"].keys() | live["parts"].keys()) - {"word/document.xml"}):
        changes = [
            changed(first["parts"].get(name, []), live["parts"].get(name, []), k)
            for k in ["a", "b"]
        ]
        if any(changes):
            report["其他区域变化"][name] = dict(zip(("显示", "还原"), changes))
    exact = [
        k for i, k in initial.items() if norm(live["comments"][i]["text"]) == norm(orig[k]["text"])
    ]
    report["统计"]["依据原文相符"] = len(exact)
    if not seen:
        # If the host removed every comment, require the operator to confirm the pairing.
        report["配对情况"] = "未匹配到原编号，需人工核对版本。"
    elif len(exact) < 0.5 * len(orig):
        report["配对情况"] = "相同依据不足一半，需先核对是否为同一份文件。"
    else:
        report["配对情况"] = "按编号匹配，仍应核对正文及已编辑批注。"
    return report
