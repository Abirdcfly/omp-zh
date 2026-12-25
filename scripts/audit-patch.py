#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
audit-patch.py —— 词表审计：对照当前 dist/cli.js 复核全部补丁词条（只读，不写文件）。

升级 omp 或改动词表后一键复查，覆盖三类不变量：

- 命中状态：每条词条在当前 bundle 中是「待替换」（from 仍在）、「已译」
  （to 的 \\uXXXX 转义形态在库）还是「未命中」（两者皆无，词表与版本失配）；
- 子串重叠：A.from 是 B.from 的子串时，按长度降序应用会先消耗 B 的命中
  （实测 `active("Flat")` ⊂ `inactive("Flat")`），属预期行为，列出备查；
- 转义不变量：cli.js 中原始 UTF-8 中文字节应为 0（补丁一律以转义写入，
  否则 bun 按 latin1 解码导致乱码）。

用法：python3 scripts/audit-patch.py [--omp <dir>] [--table <dir>]
退出码：0 = 无未命中且无原始中文字节；1 = 存在未命中或原始中文字节。
"""
import importlib.util
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def load_patch_tool():
    """加载同目录 patch-omp.py，复用其定位、词表加载与转义逻辑，保证口径一致。"""
    spec = importlib.util.spec_from_file_location("patch_omp", HERE / "patch-omp.py")
    if spec is None or spec.loader is None:
        sys.exit("无法加载 patch-omp.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def main() -> None:
    # 禁用字节码缓存，避免 importlib 编译 patch-omp.py 时留下 __pycache__。
    sys.dont_write_bytecode = True
    pt = load_patch_tool()
    pkg_dir = pt.locate_pkg()
    argv = sys.argv[1:]
    table_dir = None
    if "--table" in argv:
        i = argv.index("--table")
        if i + 1 < len(argv):
            table_dir = Path(argv[i + 1]).resolve()
    version, entries = pt.load_entries(pkg_dir, table_dir)
    buf = (pkg_dir / "dist" / "cli.js").read_bytes()
    print(f"omp {version} · 词表 {len(entries)} 条 · cli.js {len(buf)} 字节")

    # ---- 命中状态 ----
    pending = applied = missed = 0
    for e in entries:
        fr = e["from"].encode("utf-8")
        to = pt.ascii_escape(e["to"])
        if buf.count(fr):
            pending += 1
        elif buf.count(to):
            applied += 1
        else:
            missed += 1
            print(f"  [未命中] ({e['area']}) {e['from'][:70]!r}")
    print(f"命中：待替换 {pending} · 已译 {applied} · 未命中 {missed}")

    # ---- 子串重叠（预期行为，列出备查）----
    # entries 已按 from 长度降序；短 from 嵌在长 from 内时，长条目先应用会消耗命中。
    overlaps: list[tuple[str, str]] = []
    n = len(entries)
    for i in range(n):
        fi = entries[i]["from"]
        for j in range(i + 1, n):
            fj = entries[j]["from"]
            if fj in fi:
                overlaps.append((fi, fj))
    if overlaps:
        print(f"子串重叠 {len(overlaps)} 组（长条目先应用消耗命中，属预期）：")
        for fi, fj in overlaps[:15]:
            print(f"  {fj[:45]!r} ⊂ {fi[:45]!r}")
        if len(overlaps) > 15:
            print(f"  … 其余 {len(overlaps) - 15} 组")
    else:
        print("子串重叠：无")

    # ---- 转义不变量 ----
    cjk = re.compile(rb"[\xe4-\xe9][\x80-\xbf][\x80-\xbf]")
    raw = sum(1 for _ in cjk.finditer(buf))
    print(f"原始 UTF-8 中文字节：{raw}" + ("（应为 0，全部以 \\uXXXX 转义写入）" if raw else " ✓"))

    sys.exit(1 if (missed or raw) else 0)


if __name__ == "__main__":
    main()