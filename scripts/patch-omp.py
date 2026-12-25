#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
patch-omp.py —— 对 omp 的 dist/cli.js 应用中文补丁。

用于 omp-zh 插件运行时无法接管的界面文案（设置页标签名/导语、对话框/面板/
选择器、状态栏/dock、命令报告、CLI 帮助等），按 patch/areas-<版本>/*.json
词表逐条替换 dist/cli.js 中的精确子串。

词表约定：
- from/to 是 dist/cli.js 中的精确子串，必须带锚点（如 label:"Appearance"、
  t:"Cancel"、`Window: ${），避免裸词命中标识符或数据值；
- 条目按 from 长度降序应用（先长后短，避免子串互相干扰）；
- from 不得是 to 的子串（加载时校验），保证重复应用幂等。

用法：
  python3 scripts/patch-omp.py dry-run  [--omp <dir>] [--table <dir>]
  python3 scripts/patch-omp.py apply    [--omp <dir>] [--table <dir>]
  python3 scripts/patch-omp.py status   [--omp <dir>] [--table <dir>]
  python3 scripts/patch-omp.py restore  [--omp <dir>]

退出码：0 = 全部命中；1 = 有未命中条目或冒烟失败（已自动还原）。
"""
import json
import re
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent


# ---------- 定位与加载 ----------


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
        sys.exit("未找到 omp 命令，可用 --omp <包目录> 指定")
    return Path(os.path.realpath(binp)).parent.parent


def ascii_escape(s: str) -> bytes:
    """编码为纯 ASCII 字节：非 ASCII → \\xNN / \\uNNNN / 代理对。

    原始 bundle 是纯 ASCII（非 ASCII 全部写成转义）；插入原始 UTF-8 后
    bun 对大文件按 latin1 解码（实测乱码），故沿用原惯例写转义。
    """
    out: list[str] = []
    for ch in s:
        cp = ord(ch)
        if cp <= 0x7E:
            out.append(ch)
        elif cp <= 0xFF:
            out.append(f"\\x{cp:02x}")
        elif cp <= 0xFFFF:
            out.append(f"\\u{cp:04x}")
        else:
            v = cp - 0x10000
            out.append(f"\\u{0xD800 + (v >> 10):04x}\\u{0xDC00 + (v & 0x3FF):04x}")
    return "".join(out).encode("ascii")

def unescaped_backticks(s: str) -> int:
    """统计未转义的反引号（模板字符串内裸反引号会终止模板）。"""
    return sum(1 for i, ch in enumerate(s) if ch == "`" and (i == 0 or s[i - 1] != "\\"))

def load_entries(pkg_dir: Path, table_dir: Path | None) -> tuple[str, list[dict]]:
    pkg_json = json.loads((pkg_dir / "package.json").read_text(encoding="utf-8"))
    version = pkg_json["version"]
    tdir = table_dir if table_dir else ROOT / "patch" / f"areas-{version}"
    if not tdir.is_dir():
        sys.exit(f"未找到词表目录：{tdir}（可用 --table 指定）")
    entries: list[dict] = []
    for f in sorted(tdir.glob("*.json")):
        data = json.loads(f.read_text(encoding="utf-8"))
        area = data.get("area", f.stem)
        for e in data.get("entries", []):
            entries.append({"from": e["from"], "to": e["to"], "area": area, "note": e.get("note", "")})
    # 校验
    seen: dict[str, str] = {}
    for e in entries:
        fr, to = e["from"], e["to"]
        if not fr or not to:
            sys.exit(f"词表条目缺少 from/to：{e}")
        if fr in to:
            sys.exit(f"from 是 to 的子串，重复应用会损坏：{fr!r}")
        m = re.match(r'^([A-Za-z]+):(["\'])', fr)
        if m and not to.startswith(m.group(0)):
            sys.exit(f"to 缺少与 from 相同的键名/引号包装：{fr!r} -> {to!r}")
        if unescaped_backticks(fr) != unescaped_backticks(to):
            sys.exit(f"from/to 反引号数量不一致（会破坏模板字符串）：{fr!r} -> {to!r}")
        if fr in seen and seen[fr] != to:
            sys.exit(f"重复的 from 且译文不同：{fr!r}")
        seen[fr] = to
        anchored = any(a in fr for a in ('"', "`", "${", "\\x", "\\u"))
        if not anchored and " " not in fr and len(fr) < 15:
            print(f"警告：条目可能缺少锚点（易误伤标识符）：{fr!r}", file=sys.stderr)
    entries.sort(key=lambda e: -len(e["from"]))  # 先长后短
    return version, entries


def backup_path(pkg_dir: Path, version: str) -> Path:
    return pkg_dir / "dist" / f"cli.js.bak-{version}"


# ---------- 核心操作 ----------


def count_occurrences(buf: bytes, needle: bytes) -> int:
    n = 0
    i = 0
    while True:
        i = buf.find(needle, i)
        if i == -1:
            return n
        n += 1
        i += len(needle)


def first_context(buf: bytes, needle: bytes, width: int = 40) -> str:
    i = buf.find(needle)
    if i == -1:
        return ""
    before = buf[max(0, i - width):i].decode("utf-8", errors="replace").replace("\n", "⏎")
    after = buf[i + len(needle):i + len(needle) + width].decode("utf-8", errors="replace").replace("\n", "⏎")
    return f"{before}⟦…⟧{after}"


def smoke_test() -> bool:
    """补丁后跑一次 omp --version，确认 bundle 仍可执行。"""
    try:
        r = subprocess.run(["omp", "--version"], capture_output=True, text=True, timeout=60)
        if r.returncode != 0:
            print(f"omp --version 退出码 {r.returncode}", file=sys.stderr)
            if r.stderr:
                print(r.stderr[:600], file=sys.stderr)
        return r.returncode == 0
    except Exception as exc:
        print(f"冒烟测试异常：{exc}", file=sys.stderr)
        return False


def cmd_dry_run(pkg_dir: Path, entries: list[dict]) -> int:
    buf = (pkg_dir / "dist" / "cli.js").read_bytes()
    applied = missed = hit = 0
    miss_list: list[dict] = []
    for e in entries:
        fr, to = e["from"].encode("utf-8"), ascii_escape(e["to"])
        n = count_occurrences(buf, fr)
        if n > 0:
            hit += 1
            ctx = first_context(buf, fr)
            print(f"[命中×{n}] ({e['area']}) {e['from'][:70]!r}")
            print(f"         {ctx[:110]}")
        elif buf.find(to) != -1:
            applied += 1
        else:
            missed += 1
            miss_list.append(e)
            print(f"[未命中] ({e['area']}) {e['from'][:70]!r}")
    print(f"\n合计 {len(entries)} 条：可替换 {hit}，已应用 {applied}，未命中 {missed}")
    return 1 if missed else 0


def cmd_apply(pkg_dir: Path, entries: list[dict], version: str) -> int:
    cli = pkg_dir / "dist" / "cli.js"
    bak = backup_path(pkg_dir, version)
    buf = cli.read_bytes()
    original = buf
    applied = missed = replaced = 0
    miss_list: list[dict] = []
    for e in entries:
        fr, to = e["from"].encode("utf-8"), ascii_escape(e["to"])
        n = count_occurrences(buf, fr)
        if n == 0:
            if buf.find(to) != -1:
                applied += 1  # 已应用过（幂等）
            else:
                missed += 1
                miss_list.append(e)
            continue
        buf = buf.replace(fr, to)
        replaced += n
    if buf == original:
        print(f"无需改动：可替换 0，已应用 {applied}，未命中 {missed}")
    else:
        if not bak.exists():
            shutil.copy2(cli, bak)
            print(f"已备份原始文件：{bak}")
        tmp = cli.with_suffix(".js.tmp")
        tmp.write_bytes(buf)
        tmp.chmod(cli.stat().st_mode & 0o777)  # 保留原文件权限（可执行位）
        os.replace(tmp, cli)
        print(f"已写入补丁：替换 {replaced} 处，涉及 {sum(1 for e in entries if True) - missed - applied} 条")
        if not smoke_test():
            shutil.copy2(bak, cli)
            print("冒烟测试失败（omp --version），已自动还原", file=sys.stderr)
            return 1
        print("冒烟测试通过（omp --version）")
    if miss_list:
        print(f"\n未命中 {missed} 条（词表与当前版本不匹配？）：", file=sys.stderr)
        for e in miss_list:
            print(f"  ({e['area']}) {e['from'][:80]!r}", file=sys.stderr)
        return 1
    print(f"全部 {len(entries)} 条就绪：本次替换 {replaced}，此前已应用 {applied}")
    return 0


def cmd_status(pkg_dir: Path, entries: list[dict], version: str) -> int:
    buf = (pkg_dir / "dist" / "cli.js").read_bytes()
    by_area: dict[str, list[int]] = {}
    for e in entries:
        fr, to = e["from"].encode("utf-8"), ascii_escape(e["to"])
        if buf.find(fr) != -1:
            state = 0  # 待替换
        elif buf.find(to) != -1:
            state = 1  # 已应用
        else:
            state = 2  # 未命中
        a = by_area.setdefault(e["area"], [0, 0, 0])
        a[state] += 1
    print(f"omp {version} · {len(entries)} 条词表")
    for area, (pend, done, miss) in sorted(by_area.items()):
        print(f"  {area}: 待替换 {pend} / 已应用 {done} / 未命中 {miss}")
    return 1 if any(m for _, (_, _, m) in by_area.items()) else 0


def cmd_restore(pkg_dir: Path, version: str) -> int:
    bak = backup_path(pkg_dir, version)
    if not bak.exists():
        sys.exit(f"未找到备份：{bak}")
    cli = pkg_dir / "dist" / "cli.js"
    shutil.copy2(bak, cli)
    print(f"已还原：{cli}")
    if not smoke_test():
        print("还原后冒烟测试仍失败，请检查备份文件", file=sys.stderr)
        return 1
    print("冒烟测试通过（omp --version）")
    return 0


def main() -> None:
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    if cmd not in ("dry-run", "apply", "status", "restore"):
        sys.exit(f"未知子命令：{cmd}（可用：dry-run / apply / status / restore）")
    pkg_dir = locate_pkg()
    argv = sys.argv[1:]
    table_dir = None
    if "--table" in argv:
        i = argv.index("--table")
        if i + 1 < len(argv):
            table_dir = Path(argv[i + 1]).resolve()
    version, entries = load_entries(pkg_dir, table_dir)
    if cmd == "restore":
        sys.exit(cmd_restore(pkg_dir, version))
    print(f"omp {version} · {pkg_dir} · 词表 {len(entries)} 条")
    if cmd == "dry-run":
        sys.exit(cmd_dry_run(pkg_dir, entries))
    if cmd == "apply":
        sys.exit(cmd_apply(pkg_dir, entries, version))
    sys.exit(cmd_status(pkg_dir, entries, version))


if __name__ == "__main__":
    main()