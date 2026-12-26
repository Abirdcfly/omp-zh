#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
extract-remaining.py —— 提取 dist/cli.js 中「尚未被词表覆盖」的界面文案候选，
产出 catalog/_extract/remaining.json 与 remaining.md 供人工整理成补丁词条。

与 extract-chrome.py 的分工：
- extract-chrome.py 从上游 src/ 抽取全部 chrome 候选（用于初次建表）；
- extract-remaining.py 在已打补丁的 cli.js 上复核这些候选，剔除已译条目
  及与既有词表 from/to 重叠的条目，只留下真正待补的词；另外对界面目录
  补扫双引号字符串字面量，覆盖 text:/empty:/fg()/section() 等形态。

用法：
  python3 scripts/extract-remaining.py [--omp <pi-coding-agent 包目录>]
                                       [--table <词表目录>]
                                       [--scope ui,modes] [--all]
                                       [--no-extra] [--out <输出前缀>]
不设 --omp 时按 `which omp` → realpath 自动定位；--scope 默认 ui。
"""
import importlib.util
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
OUT_DIR = ROOT / "catalog" / "_extract"

STR_RE = re.compile(r'"((?:[^"\\]|\\.)*)"')

def load_module(name: str, filename: str):
    spec = importlib.util.spec_from_file_location(name, HERE / filename)
    if spec is None or spec.loader is None:
        sys.exit(f"无法加载 {filename}")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def suggest_from(buf: bytes, c: dict) -> tuple[str, int]:
    """给出候选在 cli.js 中的带锚点形态，并统计其出现次数。"""
    forms = [f.encode("utf-8") for f in ec.escape_forms(c["text"])]
    for f in forms:
        positions = []
        start = 0
        while len(positions) < 3:
            pos = buf.find(f, start)
            if pos == -1:
                break
            positions.append(pos)
            start = pos + 1
        if not positions:
            continue
        # 优先取带引号/反引号包装的完整字面量（唯一命中时）
        if len(positions) == 1:
            p = positions[0]
            for q in (b'"', b"'"):
                if p > 0 and buf[p - 1:p] == q and buf[p + len(f):p + len(f) + 1] == q:
                    cand = q + f + q
                    if buf.count(cand) == 1:
                        return cand.decode("ascii", "replace"), 1
        return f.decode("ascii", "replace"), sum(buf.count(x) for x in set(forms))
    return "", 0

def is_ui_literal(s: str) -> bool:
    """双引号字面量是否像界面散文（text:/empty:/fg()/section() 等）。"""
    s = s.strip()
    if len(s) < 6 or " " not in s:
        return False
    words = re.findall(r"[A-Za-z]{2,}", s)
    if len(words) < 2 or sum(len(w) for w in words) < 8:
        return False
    if s.startswith(("http://", "https://", "/", ".", "~")):
        return False
    if ec.CODE_CHAR_RE.search(s) or ec.FILENAME_RE.search(s):
        return False
    if ec.SQL_RE.search(s) or ec.TYPE_SCHEMA_RE.search(s) or ec.CAMEL_RE.search(s):
        return False
    # 排除枚举/协议常量（全大写短词或下划线连接）
    if re.fullmatch(r"[A-Z0-9_ :.,/-]+", s):
        return False
    return True


def scan_extra(scope: list[str]) -> int:
    """补扫界面目录中的双引号字符串字面量。"""
    added = 0
    for path in sorted(ec.SRC_DIR.rglob("*.ts")) + sorted(ec.SRC_DIR.rglob("*.tsx")):
        rel = str(path.relative_to(ec.SRC_DIR))
        if scope != [""] and not any(rel.startswith(p + "/") for p in scope):
            continue
        if not ec.in_scope(rel):
            continue
        code = path.read_text(encoding="utf-8", errors="replace")
        for m in STR_RE.finditer(code):
            inner = m.group(1)
            if len(inner) < 6:
                continue
            text = ec.unescape_str(inner).strip()
            if is_ui_literal(text):
                ec.add_candidate(CANDS, text, "literal", '"', rel)
                added += 1
    return added


def main() -> None:
    global ec, CANDS
    argv = sys.argv[1:]
    table_dir = None
    scope = ["ui"]
    out_prefix = OUT_DIR / "remaining"
    extra = True

    if "--omp" in argv:
        i = argv.index("--omp")
        pkg_override = argv[i + 1] if i + 1 < len(argv) else None
    else:
        pkg_override = None
    # 让 extract-chrome.py 复用同一个包定位结果
    sys.argv = ["extract-chrome.py"] + (["--omp", pkg_override] if pkg_override else [])
    ec = load_module("extract_chrome", "extract-chrome.py")
    pt = load_module("patch_omp", "patch-omp.py")
    pkg_dir = ec.PKG_DIR
    version = ec.VERSION
    if "--table" in argv:
        i = argv.index("--table")
        table_dir = Path(argv[i + 1]).resolve()
    if "--all" in argv:
        scope = [""]
    elif "--scope" in argv:
        i = argv.index("--scope")
        scope = [s.strip() for s in argv[i + 1].split(",") if s.strip()]
    if "--no-extra" in argv:
        extra = False
    if "--out" in argv:
        i = argv.index("--out")
        out_prefix = Path(argv[i + 1]).resolve()

    tdir = table_dir or ROOT / "patch" / f"areas-{version}"
    if not tdir.is_dir():
        sys.exit(f"未找到词表目录：{tdir}")

    froms: list[str] = []
    tos: list[bytes] = []
    for f in sorted(tdir.glob("*.json")):
        for e in json.loads(f.read_text(encoding="utf-8")).get("entries", []):
            froms.append(e["from"])
            tos.append(pt.ascii_escape(e["to"]))

    CANDS, n_files = ec.scan_src()
    n_extra = scan_extra(scope) if extra and scope != [""] else 0
    checked = ec.check_bundle(CANDS)
    buf = ec.BUNDLE_PATH.read_bytes()

    rem: list[dict] = []
    for c in checked:
        if not c["found"]:
            continue  # 已不在 cli.js 中（已译或不存在）
        if scope != [""] and not any(c["files"][0].startswith(p + "/") for p in scope):
            continue
        forms = [f.encode("utf-8") for f in ec.escape_forms(c["text"])]
        # 与既有词表 from 重叠：从原始备份重新 apply 时会被长条目先消耗
        if any(f in fr.encode("utf-8") for f in forms for fr in froms):
            continue
        # 已出现在既有译文里（保留的英文专名/键名等）
        if any(f in to for f in forms for to in tos):
            continue
        suggested, count = suggest_from(buf, c)
        c["suggestedFrom"] = suggested
        c["count"] = count
        c["safe"] = count == 1 and len(c["text"]) >= 8 and " " in c["text"]
        rem.append(c)

    by_file: dict[str, list[dict]] = defaultdict(list)
    for c in rem:
        by_file[c["files"][0]].append(c)

    out_prefix.parent.mkdir(parents=True, exist_ok=True)
    json_path = out_prefix.with_suffix(".json")
    md_path = out_prefix.with_suffix(".md")
    json_path.write_text(json.dumps({
        "version": version,
        "pkgDir": str(pkg_dir),
        "table": str(tdir),
        "scope": scope,
        "filesScanned": n_files,
        "extraLiterals": n_extra,
        "total": len(rem),
        "candidates": rem,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    lines = [f"# omp {version} 剩余未汉化候选（{len(rem)} 条）", ""]
    for rel in sorted(by_file):
        for c in by_file[rel]:
            ctx = c["context"].replace("⟦…⟧", " ⟦…⟧ ")
            flag = "✓" if c["safe"] else " "
            lines.append(f"- {flag} [{c['kind']}] `{c['text']}` ×{c['count']}  ⇒ `{c['suggestedFrom']}`  … {ctx}")
    md_path.write_text("\n".join(lines), encoding="utf-8")

    print(f"omp {version} · 词表 {len(froms)} 条 · 补扫字面量 {n_extra} 处")
    print(f"剩余候选：{len(rem)} 条（{len(by_file)} 个文件）")
    print(f"产物：{json_path}\n      {md_path}")


if __name__ == "__main__":
    main()
