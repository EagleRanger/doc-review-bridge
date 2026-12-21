"""ReviewBridge user-profile setup for Windows WPS Writer, with read-only diagnostics."""

import argparse
import csv
import hashlib
import json
import os
import re
import subprocess
import sys
import uuid
from pathlib import Path
from xml.etree import ElementTree as ET
from xml.parsers import expat

NAME = "ReviewBridge"
SKILL_VERSION = "1.0.2"
# The existing WPS registration stays in place. Only the official prior pane may be upgraded.
PRIOR_PANE = (
    "0dc08f2eaa0a528aa2777847c7fd3552"
    "9e0fc5d8fb4bcfca8a8c143c4923f3f2"
)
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
ENTRY = {"name": NAME, "enable": "enable_dev", "url": "file://", "type": "wps", "version": VERSION}
WATCH = {"wps.exe", "wpscloudsvr.exe", "ksolaunch.exe"}
BUSY = "请先保存工作并正常退出 WPS（含托盘与后台组件），再运行 check。未强制结束任何进程。"


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def direct(path):
    return (
        not path.is_symlink()
        and path.resolve().parent == path.parent.resolve()
        and not getattr(path, "is_junction", lambda: False)()
    )


def fingerprint(path):
    require(path.is_dir() and direct(path), "加载项目录缺失或存在重定向。")
    values = {}
    for p in path.rglob("*"):
        require(
            direct(p) and p.resolve().is_relative_to(path.resolve()), "检测到重定向的加载项文件。"
        )
        if p.is_file():
            values[p.relative_to(path).as_posix()] = hashlib.sha256(p.read_bytes()).hexdigest()
        elif p.is_dir():
            require(p.relative_to(path).as_posix() == "i", "发现额外目录，请先人工核查。")
    require(set(values) == FILES, "加载项文件不完整或含有额外文件。")
    return values


def previous(sig):
    return {**sig, "pane.html": PRIOR_PANE}


def payload_state(target):
    before, sig = fingerprint(target), fingerprint(ASSETS)
    return "match" if before == sig else "upgradeable" if before == previous(sig) else "modified"


def readconf(conf):
    require(direct(conf), "配置路径重定向，未操作。")
    if not conf.exists():
        return None, ET.Element("jsplugins")
    raw = conf.read_bytes()
    raw.decode("utf-8-sig")
    require(b"<!DOCTYPE" not in raw.upper() and b"\x00" not in raw, "不支持此 XML 格式。")
    tree = ET.fromstring(raw)
    require(tree.tag == "jsplugins", "publish.xml 根元素不是 jsplugins。")
    return raw, tree


def paths(base):
    target = base / (NAME + "_" + VERSION)
    conf = base / "publish.xml"
    require(all(direct(p) for p in (base, target, conf)), "加载项或配置路径重定向，未操作。")
    return target, conf


def running_wps():
    """One read-only OS process snapshot; ignore locale-specific extra columns."""
    if sys.platform != "win32":
        raise ValueError("只支持 Windows 桌面 WPS 的用户级登记。")
    cmd = Path(os.environ["SystemRoot"]) / "System32" / "tasklist.exe"
    try:
        r = subprocess.run(
            [str(cmd), "/FO", "CSV", "/NH"],
            capture_output=True,
            check=True,
            timeout=15,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        records = list(csv.reader(r.stdout.decode("mbcs", errors="replace").splitlines()))
    except (OSError, subprocess.SubprocessError, csv.Error) as e:
        raise ValueError("无法读取系统进程清单，请检查系统权限后重试。") from e
    require(
        any(len(v) >= 2 and v[1].isdigit() for v in records), "系统进程清单不可用，未改动配置。"
    )
    return sorted({v[0].casefold() for v in records if v and v[0].casefold() in WATCH})


def idle(probe):
    busy = probe()
    require(not busy, "、".join(busy) + " " + BUSY)


def identify(tree):
    matches = [node for node in tree if node.get("name", "").casefold() == NAME.casefold()]
    if not matches:
        return "absent"
    if len(matches) > 1:
        return "duplicate"
    e = matches[0]
    if (
        e.tag != "jsplugin"
        or e.get("name") != NAME
        or e.get("type") != "wps"
        or e.get("version") != VERSION
    ):
        return "foreign"
    if e.get("enable") == ENTRY["enable"] and e.get("url") == ENTRY["url"]:
        return "local"
    # Migrate only v1.0.0's known, inert registration. Never enable a disabled/remote entry.
    if (
        e.get("enable") == "true"
        and e.get("url") == ""
        and len(e) == 0
        and not (e.text or "").strip()
        and all(
            k in ENTRY or (k in ("install", "versionUrl", "debug") and v == "")
            for k, v in e.attrib.items()
        )
    ):
        return "legacy"
    return "custom"


def changed_xml(raw, tree, state):
    """Preserve BOM, comments, whitespace and other add-ins byte for byte."""
    entry = ET.Element("jsplugin", ENTRY)
    data = ET.tostring(entry, encoding="utf-8")
    if raw is None:
        tree.append(entry)
        return ET.tostring(tree, encoding="utf-8", xml_declaration=True)
    if state == "local":
        return raw
    require(state in ("absent", "legacy"), "登记冲突，请核对现有配置。")
    parser = expat.ParserCreate()
    depth = 0
    spans = {}

    def start(name, attrs):
        nonlocal depth
        if depth == 0:
            spans["root"] = parser.CurrentByteIndex
        if depth == 1 and attrs.get("name") == NAME:
            spans["start"] = parser.CurrentByteIndex
        depth += 1

    def end(name):
        nonlocal depth
        depth -= 1
        if depth == 0:
            spans["close"] = parser.CurrentByteIndex
        if depth == 1 and "start" in spans and "end" not in spans:
            spans["end"] = parser.CurrentByteIndex

    parser.StartElementHandler = start
    parser.EndElementHandler = end
    parser.Parse(raw, True)
    if state == "legacy":
        lo, hi = spans["start"], spans["end"]
        if not raw[lo:hi].rstrip().endswith(b"/>"):
            closing = re.match(rb"</jsplugin\s*>", raw[hi:])
            require(
                closing is not None and b"<!--" not in raw[lo:hi] and b"<?" not in raw[lo:hi],
                "旧登记含自定义内容，请先核对。",
            )
            hi += closing.end()
        new = raw[:lo] + data + raw[hi:]
    else:
        hi = spans["close"]
        if raw[spans["root"] : hi].rstrip().endswith(b"/>") and raw[hi : hi + 2] != b"</":
            new = raw[: hi - 2] + b">" + data + b"</jsplugins>" + raw[hi:]
        else:
            require(raw[hi:].startswith(b"</jsplugins"), "无法安全定位配置尾部。")
            nl = b"\r\n" if b"\r\n" in raw else b"\n"
            new = raw[:hi] + b"    " + data + nl + raw[hi:]
    updated = ET.fromstring(new)
    require(identify(updated) == "local", "新登记校验未通过。")

    def others(t):
        return [ET.tostring(e) for e in t if e.get("name") != NAME]

    # Verify semantics independent of indentation added after an existing element.
    def elements(t):
        return [(v.tag, v.attrib, v.text, list(v.itertext())) for v in t if v.get("name") != NAME]

    require(elements(tree) == elements(updated), "其他加载项发生变化，未写入。")
    return new


def runtime_state(base, target):
    """The runtime cache is an observation, never a source of write authority."""
    file = base / "authaddin.json"
    if not file.exists():
        return "unknown"
    if not direct(file):
        return "unreadable"
    try:
        data = json.loads(file.read_text("utf-8-sig"))["wps"]
        items = data.values() if isinstance(data, dict) else data
        entries = [e for e in items if isinstance(e, dict) and e.get("name") == NAME]
        if not entries:
            return "unknown"

        def same(e):
            return isinstance(e.get("path"), str) and os.path.normcase(
                os.path.normpath(e["path"])
            ) == os.path.normcase(os.path.normpath(str(target)))

        matches = [e for e in entries if same(e)]
        if len(matches) != 1:
            return "path_unconfirmed"
        item = matches[0]
        if item.get("enable") is False:
            return "disabled"
        if item.get("isload") is True and item.get("enable") is True:
            return "load_recorded"
        return "not_loaded" if item.get("isload") is False else "unknown"
    except (OSError, ValueError, TypeError, KeyError):
        return "unreadable"


def check(base, probe=running_wps):
    status = {
        "skill_version": SKILL_VERSION,
        "addin_version": VERSION,
        "assets": len(fingerprint(ASSETS)),
        "writer_target": "Windows WPS",
        "running_on": sys.platform,
    }
    if base is None:
        return {
            **status,
            "profile": "unavailable",
            "next": "当前环境只检查随包文件，WPS 登记需 Windows 用户配置。",
        }
    target, conf = paths(base)
    try:
        status["processes"] = probe()
    except (OSError, ValueError) as err:
        status.update(processes=None, process_error=str(err))
    try:
        state = identify(readconf(conf)[1])
    except (OSError, ValueError, ET.ParseError):
        state = "invalid_xml"
    installed = "absent"
    if target.exists():
        try:
            installed = payload_state(target)
        except (ValueError, OSError):
            installed = "incomplete_or_redirected"
    host = runtime_state(base, target)
    status.update(registration=state, payload=installed, runtime=host)
    if state not in ("local", "legacy", "absent") or installed not in ("match", "upgradeable", "absent"):
        msg = "同名项、配置或组件存在差异，请保留现场核对。"
    elif host == "disabled":
        msg = "请在 WPS 中确认此加载项的启用状态与信任设置。"
    elif state == "local" and installed == "match":
        msg = (
            "已找到对应目录的加载记录。"
            if host == "load_recorded"
            else "登记与文件匹配，尚未确认本次加载。"
        ) + "用 WPS 打开样稿，核对“文档校审 → 查看依据”和 R001。"
    elif status["processes"] is None:
        msg = "无法确认后台状态，请核实后再安装。"
    elif status["processes"]:
        msg = BUSY
    elif installed == "upgradeable":
        msg = "识别到原版侧栏。运行 install 预览原位更新，无需先卸载。"
    elif state == "legacy":
        msg = "识别到旧版空地址，运行 install 预览修复。"
    else:
        msg = "运行 install 预览用户级安装。"
    status["next"] = msg
    return status


def register(base, apply=False, probe=running_wps):
    target, conf = paths(base)
    sig = fingerprint(ASSETS)
    raw, tree = readconf(conf)
    state = identify(tree)
    require(
        state in ("local", "legacy", "absent"),
        "同名项重复、被禁用、版本不同或已有其他部署方式，未覆盖。",
    )
    payload = target.exists()
    prior = fingerprint(target) if payload else {}
    upgrade = payload and prior == previous(sig) and prior != sig
    if payload:
        require(prior == sig or upgrade, "已有目录与发行件不同，保留本地改动。")
    if payload and not upgrade and state == "local":
        return {
            "mode": "unchanged",
            "registration": state,
            "files": len(sig),
            "runtime": runtime_state(base, target),
            "next": "文件和登记已匹配，保留现状。请通过 check 和 R001 确认宿主加载情况。",
        }
    require(runtime_state(base, target) != "disabled", "WPS 已禁用此加载项，请在 WPS 内核对。")
    new = changed_xml(raw, tree, state)
    action = "upgrade" if upgrade else "repair" if state != "absent" or payload else "install"
    if not apply:
        active = probe()
        return {
            "mode": "preview",
            "action": action,
            "registration": state,
            "destination": str(target),
            "profile": str(conf),
            "files": len(sig),
            "reuse_files": payload and not upgrade,
            "entry": ENTRY,
            "processes": active,
            "next": ("仅预览。" + BUSY) if active else "仅预览。确认后用 install --apply 执行。",
        }
    idle(probe)
    base.mkdir(parents=True, exist_ok=True)
    backup = base.parent / (NAME + "-rollback-" + uuid.uuid4().hex[:12])
    backup.mkdir()
    if raw is not None:
        (backup / "before.xml").write_bytes(raw)
    (backup / "installed.xml").write_bytes(new)
    (backup / "files.json").write_text(json.dumps(sig, sort_keys=True), "utf8")
    (backup / "action.json").write_text(
        json.dumps({"reuse_files": payload, "had_profile": raw is not None, "upgrade": upgrade}), "utf8"
    )
    stage = backup / "payload"
    if not payload:
        stage.mkdir()
        for name in sig:
            f = stage / name
            f.parent.mkdir(exist_ok=True)
            with f.open("xb") as stream:
                stream.write((ASSETS / name).read_bytes())
        require(fingerprint(stage) == sig, "安装目录核对失败。")
    pane = target / "pane.html"
    saved, fresh = backup / "before.html", backup / "new.html"
    if upgrade:
        saved.write_bytes(pane.read_bytes())
        fresh.write_bytes((ASSETS / "pane.html").read_bytes())
        require(hashlib.sha256(saved.read_bytes()).hexdigest() == PRIOR_PANE
                and hashlib.sha256(fresh.read_bytes()).hexdigest() == sig["pane.html"],
                "侧栏文件已变化。")
    tmp = backup / "config.new"
    tmp.write_bytes(new)
    idle(probe)
    require(readconf(conf)[0] == raw, "检查期间配置已更新，停止操作。")
    if not payload:
        require(not target.exists(), "目标目录已变化。")
        stage.rename(target)
    elif upgrade:
        require(fingerprint(target) == prior, "检查期间加载项变化，停止更新。")
        os.replace(fresh, pane)
    try:
        require(fingerprint(target) == sig and readconf(conf)[0] == raw, "配置或文件已变化。")
        if raw is None:
            tmp.rename(conf)
        elif new != raw:
            os.replace(tmp, conf)
    except Exception:
        if upgrade and fingerprint(target) == sig:
            os.replace(saved, pane)
        if not payload and not stage.exists() and fingerprint(target) == sig:
            target.rename(stage)
        raise
    require(
        readconf(conf)[0] == new and fingerprint(target) == sig,
        "写后核验未通过，请保留回执 " + backup.name,
    )
    return {
        "mode": "upgraded" if upgrade else "repaired" if action == "repair" else "registered",
        "rollback": backup.name,
        "files": len(sig),
        "reuse_files": payload and not upgrade,
        "next": "启动 WPS 后运行 check，检查文档校审页签和 R001 侧栏。",
    }


def rollback(base, token, apply=False, probe=running_wps):
    require(re.fullmatch(NAME + r"-rollback-[0-9a-f]{12}", token), "无效回执名。")
    target, conf = paths(base)
    backup = base.parent / token
    require(backup.is_dir() and direct(backup), "回执路径不正确。")
    old = backup / "before.xml"
    meta = backup / "action.json"
    retired = backup / "retired"
    for name in (
        "before.xml",
        "installed.xml",
        "files.json",
        "action.json",
        "retired",
        "reverted",
        "config.restore",
        "before.html",
        "after.html",
        "removed.xml",
    ):
        require(direct(backup / name), "回执含有重定向文件。")
    require(
        not any((backup / k).exists() for k in ("retired", "reverted", "removed.xml")),
        "此回执已使用。",
    )
    expected = (backup / "installed.xml").read_bytes()
    sig = json.loads((backup / "files.json").read_text("utf8"))
    require(
        readconf(conf)[0] == expected and sig == fingerprint(target)
        and sig in (fingerprint(ASSETS), previous(fingerprint(ASSETS))),
        "安装后配置或目录有改动，停止回滚，保留现状。",
    )
    before, tree = readconf(old)
    upgrade = False
    if meta.exists():
        rec = json.loads(meta.read_text("utf8"))
        keep = rec["reuse_files"]
        upgrade = rec.get("upgrade", False)
        require(type(upgrade) is bool, "回执类型错误。")
        if upgrade:
            saved, recovered = backup / "before.html", backup / "after.html"
            require(keep is True and sig == fingerprint(ASSETS) and not recovered.exists()
                    and hashlib.sha256(saved.read_bytes()).hexdigest() == PRIOR_PANE,
                    "旧版侧栏或回执不一致。")
        require(
            type(keep) == bool
            and rec["had_profile"] == old.exists()
            and changed_xml(before, tree, identify(tree)) == expected,
            "回执与原始配置不匹配。",
        )
    else:
        # Original v1.0.0 receipts covered new installations only.
        keep = False
        require(
            identify(ET.fromstring(expected)) == "legacy" and identify(tree) == "absent",
            "回执版本无法核对。",
        )
        before_rows = [ET.tostring(e).strip() for e in tree]
        after_rows = [
            ET.tostring(e).strip() for e in ET.fromstring(expected) if e.get("name") != NAME
        ]
        require(before_rows == after_rows, "其他加载项有改动。")
    if not apply:
        return {"mode": "preview rollback", "keep_files": keep, "processes": probe()}
    idle(probe)
    if before is not None:
        tmp = backup / "config.restore"
        with tmp.open("xb") as f:
            f.write(before)
    try:
        idle(probe)
        require(readconf(conf)[0] == expected and fingerprint(target) == sig, "回滚前状态变化。")
        if upgrade:
            recovered.write_bytes((target / "pane.html").read_bytes())
            require(hashlib.sha256(recovered.read_bytes()).hexdigest() == sig["pane.html"],
                    "回滚时侧栏发生改变。")
            os.replace(saved, target / "pane.html")
        elif not keep:
            target.rename(retired)
        try:
            if before is None:
                conf.rename(backup / "removed.xml")
            elif expected != before:
                os.replace(tmp, conf)
        except Exception:
            if upgrade and fingerprint(target) == previous(sig):
                os.replace(target / "pane.html", saved)
                os.replace(recovered, target / "pane.html")
            elif not keep:
                retired.rename(target)
            raise
    finally:
        if before is not None and tmp.exists() and tmp.read_bytes() == before:
            tmp.unlink()
    require(
        readconf(conf)[0] == before
        and (fingerprint(target) == (previous(sig) if upgrade else sig) if keep else not target.exists()),
        "回滚读回不一致。",
    )
    (backup / "reverted").touch(exist_ok=False)
    return {"mode": "rolled back", "kept_existing_files": keep}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action", choices=["check", "install", "rollback"], nargs="?", default="check"
    )
    parser.add_argument("--receipt")
    parser.add_argument("--apply", action="store_true")
    a = parser.parse_args()
    base = None
    if sys.platform == "win32" and os.environ.get("APPDATA"):
        home = Path(os.environ["APPDATA"]).resolve()
        base = home / "Kingsoft" / "wps" / "jsaddons"
        require(base.resolve().is_relative_to(home), "用户配置路径发生重定向。")
    if a.action == "check":
        if a.apply:
            parser.error("check 仅支持只读检查。")
        return check(base)
    if base is None:
        parser.error("需要 Windows 桌面 WPS 用户配置目录。")
    if a.action == "install":
        return register(base, a.apply)
    return rollback(base, a.receipt or "", a.apply)


if __name__ == "__main__":
    try:
        print(json.dumps(main(), ensure_ascii=False))
    except (ValueError, OSError, ET.ParseError, expat.ExpatError, KeyError) as err:
        print(json.dumps({"error": str(err)}, ensure_ascii=False), file=sys.stderr)
        sys.exit(2)
