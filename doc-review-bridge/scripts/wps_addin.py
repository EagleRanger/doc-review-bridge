"""Optional Windows WPS Writer user-profile registration. No network, no auto-run."""

import argparse
import hashlib
import json
import os
import sys
import uuid
from pathlib import Path
from xml.etree import ElementTree as ET

NAME = "ReviewBridge"
VERSION = "1.0.0"
ASSETS = Path(__file__).resolve().parents[1] / "assets" / "wps"
FILES = {
    "index.html",
    "manifest.xml",
    "pane.html",
    "ribbon.xml",
    "ribbon.js",
    "i/files.svg",
    "i/locate.svg",
}


def require(v, msg):
    if not v:
        raise ValueError(msg)


def fingerprint(path):
    values = {}
    for p in path.rglob("*"):
        require(
            not p.is_symlink() and p.resolve().is_relative_to(path.resolve()),
            "Unexpected redirected asset",
        )
        if p.is_file():
            values[p.relative_to(path).as_posix()] = hashlib.sha256(p.read_bytes()).hexdigest()
    require(set(values) == FILES, "Unexpected WPS files")
    return values


def readconf(conf):
    raw = conf.read_bytes() if conf.exists() else None
    if raw is None:
        return None, ET.Element("jsplugins")
    require(b"<!DOCTYPE" not in raw.upper(), "Unsupported XML")
    root = ET.fromstring(raw)
    require(root.tag == "jsplugins", "Unexpected WPS profile schema")
    return raw, root


def paths(base):
    files = [base / (NAME + "_" + VERSION), base / "publish.xml"]
    for p in files:
        require(not p.is_symlink() and p.resolve().parent == base.resolve(), "Redirected WPS path")
    return files


def register(base, apply=False):
    target, conf = paths(base)
    sig = fingerprint(ASSETS)
    raw, tree = readconf(conf)
    require(
        not target.exists()
        and not any(e.get("name", "").casefold() == NAME.casefold() for e in tree),
        "Existing ReviewBridge detected. No overwrite.",
    )
    entry = ET.Element(
        "jsplugin",
        name=NAME,
        type="wps",
        version=VERSION,
        enable="true",
        url="",
        install="",
        versionUrl="",
        debug="",
    )
    if raw is None:
        tree.append(entry)
        new = ET.tostring(tree, encoding="utf-8", xml_declaration=True)
    elif raw.decode("utf-8-sig").strip().endswith("/>"):
        pos = raw.rfind(b"/>")
        new = (
            raw[:pos]
            + b">"
            + ET.tostring(entry, encoding="utf-8")
            + b"</jsplugins>"
            + raw[pos + 2 :]
        )
    else:
        raw.decode("utf-8-sig")
        pos = raw.rfind(b"</jsplugins>")
        require(pos >= 0, "Unexpected profile encoding or format")
        new = raw[:pos] + b"    " + ET.tostring(entry, encoding="utf-8") + b"\n" + raw[pos:]
    require(
        len([x for x in ET.fromstring(new) if x.get("name") == NAME]) == 1,
        "Profile validation failed",
    )
    if not apply:
        return {
            "mode": "preview",
            "destination": str(target),
            "profile": str(conf),
            "files": len(sig),
        }
    base.mkdir(parents=True, exist_ok=True)
    backup = base.parent / (NAME + "-rollback-" + uuid.uuid4().hex[:12])
    backup.mkdir()
    if raw is not None:
        (backup / "before.xml").write_bytes(raw)
    (backup / "installed.xml").write_bytes(new)
    (backup / "files.json").write_text(json.dumps(sig, sort_keys=True), "utf8")
    stage = backup / "payload"
    stage.mkdir()
    for name in sig:
        f = stage / name
        f.parent.mkdir(exist_ok=True)
        with f.open("xb") as stream:
            stream.write((ASSETS / name).read_bytes())
    require(fingerprint(stage) == sig and readconf(conf)[0] == raw, "Source or WPS profile changed")
    stage.rename(target)
    try:
        temp = backup / "config.new"
        temp.write_bytes(new)
        require(readconf(conf)[0] == raw, "WPS profile changed")
        if raw is None:
            temp.rename(conf)
        else:
            os.replace(temp, conf)
    except Exception:
        target.rename(stage)
        raise
    require(readconf(conf)[0] == new and fingerprint(target) == sig, "Review installed files")
    return {"mode": "registered", "rollback": backup.name, "files": len(sig)}


def rollback(base, token, apply=False):
    import re

    require(re.fullmatch(NAME + r"-rollback-[0-9a-f]{12}", token), "Bad receipt")
    target, conf = paths(base)
    backup = base.parent / token
    require(
        backup.resolve().parent == base.parent.resolve() and not backup.is_symlink(),
        "Unexpected receipt path",
    )
    expected = (backup / "installed.xml").read_bytes()
    require(
        readconf(conf)[0] == expected
        and fingerprint(target) == json.loads((backup / "files.json").read_text("utf8")),
        "Profile or add-in changed. Leave it intact and review manually.",
    )
    old = backup / "before.xml"
    retired = backup / "retired"
    require(not retired.exists(), "Already rolled back")
    if old.exists():
        readconf(old)
    if not apply:
        return {"mode": "preview rollback", "destination": str(target)}
    target.rename(retired)
    try:
        require(readconf(conf)[0] == expected, "WPS profile changed")
        if old.exists():
            tmp = backup / "config.restore"
            tmp.write_bytes(old.read_bytes())
            os.replace(tmp, conf)
        else:
            conf.rename(backup / "removed.xml")
    except Exception:
        retired.rename(target)
        raise
    return {"mode": "rolled back", "retained": str(retired)}


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=["check", "install", "rollback"], nargs="?", default="check")
    p.add_argument("--receipt")
    p.add_argument("--apply", action="store_true")
    a = p.parse_args()
    if a.action == "check":
        print(
            json.dumps(
                {
                    "assets": len(fingerprint(ASSETS)),
                    "writer_target": "Windows WPS",
                    "running_on": sys.platform,
                }
            )
        )
    else:
        if sys.platform != "win32" or not os.environ.get("APPDATA"):
            p.error("Windows user profile required")
        home = Path(os.environ["APPDATA"]).resolve()
        base = home / "Kingsoft" / "wps" / "jsaddons"
        require(base.resolve().is_relative_to(home), "Redirected profile")
        if a.action == "install":
            result = register(base, a.apply)
        else:
            result = rollback(base, a.receipt or "", a.apply)
        print(json.dumps(result, ensure_ascii=False))
