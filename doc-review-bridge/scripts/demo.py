"""Make a fictional example and test a separate reviewer copy, entirely offline."""

import argparse
import json
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from document import COMM, MAIN, REL, need, node, sequence, words
from lxml import etree as ET
from native import W, sha, xml
from review import build, check, collect, handoff, inspect_file, load, save


def fixture(file, lines):
    root = ET.Element(W + "document", nsmap={"w": W[1:-1]})
    body = node("body")
    root.append(body)
    for i, line in enumerate(lines):
        p = node("p")
        body.append(p)
        for part in (line[:5], line[5:]):
            if part:
                p.append(words(node("r"), False, part))
    sec = node("sectPr")
    sec.append(node("pgSz", w=11906, h=16838))
    body.append(sec)
    with ZipFile(file, "x", ZIP_DEFLATED) as f:
        f.writestr(
            "[Content_Types].xml",
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>',
        )
        f.writestr(
            "_rels/.rels",
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="'
            + REL
            + 'officeDocument" Target="word/document.xml"/></Relationships>',
        )
        f.writestr(MAIN, ET.tostring(root, encoding="UTF-8", xml_declaration=True))


def makepdf(file, pages):
    import pymupdf as pdf

    with pdf.open() as book:
        for i, lines in enumerate(pages, 1):
            p = book.new_page(width=550, height=440)
            p.draw_rect((0, 0, 550, 7), color=None, fill=(0.07, 0.33, 0.66))
            for j, s in enumerate(lines):
                p.insert_text(
                    (42, 68 + 50 * j),
                    s,
                    fontname="china-s",
                    fontsize=18 if j == 0 else 13,
                    color=(0.11, 0.21, 0.32),
                )
            p.insert_text((42, 400), f"DEMO    /    {i:02d}", fontsize=10, color=(0.13, 0.31, 0.61))
        book.save(file, deflate=True)


def simulate(source, target):
    with ZipFile(source) as z, ZipFile(target, "x", ZIP_DEFLATED) as f:
        root = xml(z.read(MAIN))
        p = sequence(root)[1]
        cm = xml(z.read(COMM))
        c = node("comment", id=901, author="示例审阅人")
        pc = node("p")
        pc.append(words(node("r"), False, "请同时注明接收人。"))
        c.append(pc)
        cm.append(c)
        r = node("r")
        r.append(node("commentReference", id=901))
        p.append(r)
        sequence(root)[3].append(words(node("r"), False, "另附交接记录。"))
        for n in z.namelist():
            f.writestr(
                n,
                ET.tostring(root, encoding="utf8")
                if n == MAIN
                else ET.tostring(cm, encoding="utf8")
                if n == COMM
                else z.read(n),
            )


def run(d, with_pdf, audit=False):
    d.mkdir(parents=True, exist_ok=False)
    lines = [
        "资料移交方案（虚构示例）",
        "交付期限为签约后五天。",
        "移交方式为录入旧系统。",
        "资料员汇总清单，清单经复核后归档。",
    ]
    initial = d / "draft.docx"
    fixture(initial, lines)
    inspect_file(initial, d / "inspect.json")
    src = ref = None
    items = [
        {
            "code": "R001",
            "paragraph": 2,
            "title": "核对交付期限",
            "old": "签约后五天",
            "new": "签约后七个工作日",
            "basis": "按交付要求替换",
            "reason": "原稿写五天。交付条款规定七个工作日，进度表也采用同一口径。",
        },
        {
            "code": "R002",
            "paragraph": 3,
            "title": "更新移交方式",
            "old": "录入旧系统",
            "new": "提交电子文件",
            "basis": "按交接流程替换",
            "reason": "移交要求指定提交电子文件，原来的系统名称已不适用。",
        },
        {
            "code": "R003",
            "paragraph": 4,
            "title": "保留归档流程",
            "old": "清单经复核后归档",
            "new": "清单经复核后归档",
            "basis": "保留原文",
            "reason": "原文已说明归档前要复核，保留现有表述。",
        },
    ]
    if with_pdf:
        src = d / "requirements.pdf"
        ref = d / "reference.pdf"
        makepdf(
            src,
            [
                [
                    "资料移交要求（虚构示例）",
                    "第一条　交付期限",
                    "应于签约后七个工作日内移交资料。",
                    "第二条　交接方式",
                    "资料员向接收人提交电子文件。",
                ],
                [
                    "进度安排（虚构示例）",
                    "起算时间为合同签订日。",
                    "资料移交期限为七个工作日。",
                    "归档工作在复核完成后开展。",
                ],
            ],
        )
        makepdf(ref, [lines])
        items[0]["evidence"] = [
            {"page": 1, "quote": "应于签约后七个工作日内移交资料。"},
            {"page": 2, "quote": "资料移交期限为七个工作日。"},
        ]
        items[1]["evidence"] = [{"page": 1, "quote": "资料员向接收人提交电子文件。"}]
        for x in items:
            x.update(reference_page=1)
    else:
        items[0].update(basis="按示例要求调整", reason="示例要求在签约后七个工作日内完成移交。")
    plan = {
        "schema": "review-plan/1",
        "input_sha256": sha(initial.read_bytes()),
        "title": "资料移交",
        "version": "第一稿",
        "changes": items,
    }
    if audit:
        plan.update(review_only=True, version="校核建议")
        for item in items:
            item["suggestion"] = item.pop("new")
            item["basis"] = "核对" if item["code"] != "R003" else "保留原文"
        items[2]["suggestion"] = "保留此句。"
        items[0]["suggestion"] = "将“五天”改为“七个工作日”。"
        items[1]["suggestion"] = "将“录入旧系统”替换为“提交电子文件”。"
    save(d / "plan.json", plan)
    info = build(initial, plan, d / "issue", src, ref, audit=audit)
    handoff(d / "issue", d / "reviewer")
    simulated = d / "simulated.docx"
    simulate(d / "issue" / info["docx"], simulated)
    data = collect(d / "issue", simulated, d / "feedback.json")
    stats = data["stats"]
    need(
        stats["批注及回复"] == stats["正文显示差异区"] == 1
        and stats["匹配依据"] == 3
        and load(d / "feedback.json")["新增批注与回复"][0]["关联"] == ["R001"],
        "Readback failed",
    )
    print(json.dumps({"verified": check(d / "issue"), "feedback": stats}, ensure_ascii=False))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("folder", type=Path)
    p.add_argument("--pdf", action="store_true")
    p.add_argument("--audit", action="store_true")
    a = p.parse_args()
    run(a.folder, a.pdf, a.audit)
