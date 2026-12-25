#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
从已安装 omp 的源码（src/）抽取「插件无法覆盖的界面文案」候选，
并逐条核对 dist/cli.js 中是否存在（含转义形态），产出
catalog/_extract/chrome.json 供人工整理成补丁词表。

抽取范围（chrome）：
- ui/**（对话框、面板、选择器、状态栏、dock、欢迎页、设置页标签等）
- modes/**（命令报告、交互模式提示，排除 settings 定义）
- cli/**、commands/**（CLI 帮助与命令说明）
- config/keybindings/**、stream/**、session/** 等（排除 settings 定义）

排除（插件运行时已覆盖或不属于界面文案）：
- 根级 settings 定义文件（ui/ 下的设置界面除外）——设置项由插件改写注册表；
- slash-commands/builtin- 开头的文件——命令说明由插件改写 spec；
- gallery-fixtures、export/html、license、测试文件——内容/数据而非 chrome。

模板静态段仅保留「散文形态」（含空格、多词、非代码符号/文件名/SQL/类型 schema），
避免 call.id、severity="、WATCHDOG.yaml 之类噪声淹没候选。

用法：
  python3 scripts/extract-chrome.py [--omp <pi-coding-agent 包目录>]
不设 --omp 时按 `which omp` → realpath 自动定位。
"""
import json
import os
import re
import shutil
import subprocess
import sys
from multiprocessing import Pool
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
OUT_DIR = ROOT / "catalog" / "_extract"

FIELD_KEYS = r"label|title|lead|subtitle|heading|hint|placeholder|description|noun|step|summary|caption"
FIELD_RE = re.compile(
    r"""\b(""" + FIELD_KEYS + r""")\s*:\s*(?:"((?:[^"\\]|\\.)*)"|'((?:[^'\\]|\\.)*)')"""
)
# {t:"..."} 或 {s:"...",t:"..."}：JSX span 文本节点
SPAN_RE = re.compile(
    r"""\{\s*(?:s\s*:\s*(?:"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*')\s*,\s*)?t\s*:\s*(?:"((?:[^"\\]|\\.)*)"|'((?:[^'\\]|\\.)*)')"""
)
TEMPLATE_RE = re.compile(r"`((?:[^`\\]|\\.)*)`")  # 反引号到反引号（近似，嵌套模板会切错，靠散文过滤兜底）
INTERP_RE = re.compile(r"\$\{[^{}]*\}")  # ${...} 近似（不处理嵌套花括号）

# ---------- 定位 omp 安装包 ----------


def locate_pkg() -> Path:
    argv = sys.argv[1:]
    if "--omp" in argv:
        i = argv.index("--omp")
        if i + 1 < len(argv):
            return Path(argv[i + 1]).resolve()
    if os.environ.get("OMP_PKG"):
        return Path(os.environ["OMP_PKG"]).resolve()
    binp = shutil.which("omp")
    if not binp:
        sys.exit("未找到 omp 命令（which omp 失败），可用 --omp <包目录> 指定")
    real = Path(os.path.realpath(binp))  # <pkg>/dist/cli.js
    return real.parent.parent


PKG_DIR = locate_pkg()
PKG_JSON = json.loads((PKG_DIR / "package.json").read_text(encoding="utf-8"))
VERSION = PKG_JSON["version"]
SRC_DIR = PKG_DIR / "src"
BUNDLE_PATH = PKG_DIR / "dist" / "cli.js"
if not SRC_DIR.is_dir() or not BUNDLE_PATH.is_file():
    sys.exit(f"未找到源码或打包文件：{SRC_DIR} / {BUNDLE_PATH}")

# ---------- 范围过滤 ----------


def is_settings_def(rel: str) -> bool:
    if rel.startswith("ui/"):
        return False
    base = Path(rel).name
    return bool(re.search(r"settings[^/]*\.tsx?$", base) or re.search(r"-settings\.tsx?$", base))


def in_scope(rel: str) -> bool:
    if is_settings_def(rel):
        return False
    if rel.startswith("slash-commands/builtin-"):
        return False
    if "gallery-fixtures" in rel:
        return False
    if rel.startswith("export/html"):
        return False
    if re.search(r"license", rel, re.I):
        return False
    if re.search(r"\.test\.|\.spec\.", rel):
        return False
    return True


# ---------- 字符串处理 ----------


def unescape_str(s: str) -> str:
    def rep(m: re.Match) -> str:
        esc = m.group(1)
        c = esc[0]
        if c == "u":
            body = esc[1:]
            if body.startswith("{"):
                body = body[1:-1]
            try:
                return chr(int(body, 16))
            except ValueError:
                return esc
        if c == "x":
            try:
                return chr(int(esc[1:], 16))
            except ValueError:
                return esc
        if c == "n":
            return "\n"
        if c == "t":
            return "\t"
        return esc

    return re.sub(r"\\(u\{[0-9a-fA-F]+\}|u[0-9a-fA-F]{4}|x[0-9a-fA-F]{2}|.)", rep, s)


def escape_forms(s: str) -> list[str]:
    """cli.js 中可能出现的转义形态（bun：0x80-0xFF 用 \\xNN，其余 \\uNNNN）。"""
    if all(0x20 <= ord(c) <= 0x7E for c in s):
        return [s]
    forms = {s}
    x, u = [], []
    for ch in s:
        cp = ord(ch)
        if 0x20 <= cp <= 0x7E:
            x.append(ch)
            u.append(ch)
        else:
            hx = format(cp, "x")
            x.append(f"\\x{hx:0>2}" if cp <= 0xFF else ch)
            u.append(f"\\u{hx:0>4}" if cp <= 0xFFFF else f"\\u{hx:0>8}")
    forms.add("".join(x))
    forms.add("".join(u))
    return list(forms)


# ---------- 模板静态段散文过滤 ----------

CODE_CHAR_RE = re.compile(r"[=|{}<>\\\[\]]")
FILENAME_RE = re.compile(r"\.(ya?ml|json|md|ts|js|txt|py|sh|toml|ini|cfg)\b", re.I)
SQL_RE = re.compile(r"\b(SELECT|FROM|WHERE|INSERT|UPDATE|DELETE|VALUES|INTO)\b")
TYPE_SCHEMA_RE = re.compile(r"\b(string|number|boolean|object|array|null)\b\s*[|><=]")
CAMEL_RE = re.compile(r"\b[a-z]+[A-Z][A-Za-z]*\b")


def is_prose_seg(raw_seg: str) -> bool:
    """模板静态段是否像界面散文（而非代码碎片）。"""
    s = raw_seg.strip()
    if len(s) < 4:
        return False
    if not re.search(r"[A-Za-z]{2,}", s):
        return False
    words = re.findall(r"[A-Za-z]{2,}", s)
    if " " not in raw_seg:
        return False  # 无空格单 token：代码碎片
    if len(words) < 2:
        # 单词前缀形态（如 "Window: "）：须以空格或冒号结尾且单词够长
        if len(words[0]) < 3:
            return False
        if not (raw_seg.endswith(" ") or raw_seg.endswith(":")):
            return False
    if CODE_CHAR_RE.search(s):
        return False
    if FILENAME_RE.search(s):
        return False
    if SQL_RE.search(s):
        return False
    if TYPE_SCHEMA_RE.search(s):
        return False
    if CAMEL_RE.search(s):
        return False
    return True


def template_segments(code: str) -> list[tuple[str, str]]:
    """返回 (静态段, 完整模板) 列表，仅散文形态。"""
    out: list[tuple[str, str]] = []
    for m in TEMPLATE_RE.finditer(code):
        body = m.group(1)
        template = m.group(0)
        for part in INTERP_RE.split(body):
            seg = unescape_str(part)
            if is_prose_seg(seg):
                out.append((seg.strip(), template))
    return out


# ---------- 候选收集 ----------


class Candidate:
    __slots__ = ("text", "kind", "pattern", "files", "templates")

    def __init__(self, text: str, kind: str, pattern: str):
        self.text = text
        self.kind = kind
        self.pattern = pattern
        self.files: list[str] = []
        self.templates: list[str] = []


def add_candidate(store: dict[str, Candidate], text: str, kind: str, pattern: str,
                  file: str, template: str | None = None) -> None:
    norm = text.strip()
    if len(norm) < 2:
        return
    if norm.startswith(("http://", "https://")):
        return
    if norm[0] in "/.~" and " " not in norm:
        return
    if not re.search(r"[A-Za-z]", norm):
        return
    if kind == "template" and len(norm) < 4:
        return
    c = store.get(norm)
    if c is None:
        c = Candidate(norm, kind, pattern)
        store[norm] = c
    if len(c.files) < 3 and file not in c.files:
        c.files.append(file)
    if template and len(c.templates) < 2 and template not in c.templates:
        c.templates.append(template)


def scan_src() -> tuple[dict[str, Candidate], int]:
    store: dict[str, Candidate] = {}
    n_files = 0
    for path in sorted(SRC_DIR.rglob("*.ts")) + sorted(SRC_DIR.rglob("*.tsx")):
        rel = str(path.relative_to(SRC_DIR))
        if not in_scope(rel):
            continue
        n_files += 1
        code = path.read_text(encoding="utf-8", errors="replace")
        for m in FIELD_RE.finditer(code):
            inner = m.group(2) or m.group(3) or ""
            if len(inner) >= 2:
                add_candidate(store, unescape_str(inner), "field", m.group(1), rel)
        for m in SPAN_RE.finditer(code):
            inner = m.group(1) or m.group(2) or ""
            if len(inner) >= 2:
                add_candidate(store, unescape_str(inner), "span", "t", rel)
        for seg, template in template_segments(code):
            add_candidate(store, seg, "template", "tpl", rel, template)
    return store, n_files


# ---------- 核对 cli.js（多进程） ----------

BUNDLE: bytes = b""


def check_one(item: tuple[str, list[str]]) -> tuple[str, bool, str, str]:
    text, forms = item
    for f in forms:
        nb = f.encode("utf-8")
        pos = BUNDLE.find(nb)
        if pos != -1:
            form = "raw" if f == text else "escaped"
            start = max(0, pos - 36)
            before = BUNDLE[start:pos].decode("utf-8", errors="replace").replace("\n", "⏎")
            after = BUNDLE[pos + len(nb):pos + len(nb) + 36].decode("utf-8", errors="replace").replace("\n", "⏎")
            return (text, True, form, f"{before}⟦…⟧{after}")
    return (text, False, "raw", "")


def check_bundle(cands: dict[str, Candidate]) -> list[dict]:
    global BUNDLE
    BUNDLE = BUNDLE_PATH.read_bytes()
    items = [(c.text, escape_forms(c.text)) for c in cands.values()]
    results: dict[str, tuple[bool, str, str]] = {}
    with Pool() as pool:
        for text, found, form, ctx in pool.imap_unordered(check_one, items, chunksize=64):
            results[text] = (found, form, ctx)
    out: list[dict] = []
    for c in cands.values():
        found, form, ctx = results[c.text]
        out.append({
            "text": c.text,
            "kind": c.kind,
            "pattern": c.pattern,
            "files": c.files,
            "templates": c.templates,
            "found": found,
            "form": form,
            "context": ctx,
        })
    out.sort(key=lambda x: (not x["found"], x["files"][0] if x["files"] else ""))
    return out


# ---------- 主流程 ----------


def main() -> None:
    cands, n_files = scan_src()
    print(f"omp 版本：{VERSION}")
    print(f"包目录：{PKG_DIR}")
    print(f"扫描文件：{n_files}")
    print(f"候选字符串：{len(cands)}，核对 cli.js …", flush=True)
    checked = check_bundle(cands)
    found = sum(1 for c in checked if c["found"])
    by_kind: dict[str, int] = {}
    for c in checked:
        by_kind[c["kind"]] = by_kind.get(c["kind"], 0) + 1
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out_path = OUT_DIR / "chrome.json"
    out_path.write_text(json.dumps({
        "version": VERSION,
        "pkgDir": str(PKG_DIR),
        "generated": subprocess.run(["date", "-u", "+%Y-%m-%dT%H:%M:%SZ"],
                                    capture_output=True, text=True).stdout.strip(),
        "filesScanned": n_files,
        "total": len(checked),
        "foundInBundle": found,
        "candidates": checked,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"命中 cli.js：{found}，未命中：{len(checked) - found}")
    print("按类型：" + " ".join(f"{k}={v}" for k, v in by_kind.items()))
    print(f"产物：{out_path}")


if __name__ == "__main__":
    main()