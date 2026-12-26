# omp-zh

[`oh-my-pi`](https://github.com/can1357/oh-my-pi)（命令 `omp`）的简体中文汉化插件。实测基线 **18.22.2**，已适配 **19.x**（实测 `omp/19.4.9`）。

装上之后，`omp` 的设置面板、斜杠命令说明、补全提示、界面文案全部显示中文；命令名、配置键名、代码标识符、路径与产品专名保持原样，避免影响可执行性。

## 覆盖范围

| 区域 | 覆盖情况 | 生效方式 |
| --- | --- | --- |
| 设置面板 | **19.x（19.8.12）：548/548 条设置项、64 个分组、359 条选项词表**；18.x：462/462 条设置项，另含 10 个标签页名与 10 条导语（19.x 标签页名/导语见已知边界） | 改写 `config/registry` 的 `ui` 元数据与 `settings-defs` 的 `TAB_GROUPS`（18.x 还有 `TAB_METADATA` / `TAB_LEADS`） |
| 斜杠命令 | 97 个顶层命令 + 178 个子命令说明 | 改写 `BUILTIN_SLASH_COMMANDS_INTERNAL` 的 spec 描述 |
| 补全 / 内联提示 | 技能命令、扩展命令、状态文案 | 包裹 `addAutocompleteProvider`，只翻译说明字段 |
| 界面文案 | 对话框、命令报告、提示卡、警告行 | 包裹 `Text` 原型的 `describe()` / `render()` |
| 助手正文 | **不翻译** | 正文走 Markdown 节点，不经过 `Text`，因此不会被误译 |

在 omp `/settings` 的插件设置里打开「缺词收集」与 `/zh-cn capture on` 等价；插件启动时会合并 `omp-plugins.lock.json` 中的插件设置（优先于 `omp-zh.json`），两处都能切换下一步收集的开关。

已知边界（上游没有对应接口，无法从插件侧改写）：

- 状态栏、footer / header 的自定义渲染（交互与 RPC 模式下 `setFooter` / `setHeader` 是空操作）；
- 19.x 起设置面板的标签页名与导语内联在未导出模块（`ui/overlays/settings/pages.ts`）中，插件侧拿不到引用；设置条目、分组、选项仍是中文；
- 19.8.x 起 `pi-tui` 改为响应式 JSX 渲染，根包不再导出旧的 `Text` 组件；插件的界面文案补丁（含缺词收集）在 19.8.x 上无法接管；
- 帮助正文、模型输出、工具原始输出（这些属于内容而非界面文案）。

插件够不着的上述界面文案，由**源码补丁工具**接管（见「源码补丁」一节）：直接替换 `dist/cli.js` 中的字符串，覆盖设置页标签名/导语、对话框/面板/选择器、状态栏/dock、命令报告、安装向导、快捷键帮助、工具视图标题等。CLI 帮助文本暂不纳入（保持英文）。

## 环境要求

- `omp` **18.22.2** 是实测基线，**19.x 同样实测通过（19.4.9）**；更低版本不保证完全生效；
- `omp` 自身以 TypeScript 源码方式加载扩展，无需预编译。

## 安装

1. 克隆仓库到本地任意目录：

   ```bash
   git clone git@github.com:red-blakTree/omp-zh.git
   ```

2. 在 omp 的 agent 配置文件 `~/.omp/agent/config.yml` 的 `extensions` 列表里加入本插件入口（路径指向克隆下来的仓库）：

   ```yaml
   extensions:
     - <仓库目录>/src/index.ts
   ```

   已有其它扩展时追加一行即可，顺序无关。

3. 重启 `omp`。

也可以用 omp 自带的扩展安装命令，参数同样指向仓库目录：

```bash
omp plugin install <仓库目录>
```

安装后输入 `/zh-cn`，能看到词表统计即表示插件已生效。

## 用法

| 命令 | 作用 |
| --- | --- |
| `/zh-cn` 或 `/zhcn` | 显示当前状态与词表统计 |
| `/zh-cn on` / `off` / `toggle` | 启用、关闭、切换中文界面（关闭即恢复原始英文，无需重启） |
| `/zh-cn scope all\|settings\|commands\|chrome` | 限定汉化范围，下次打开 `/settings` 生效 |
| `/zh-cn reload` | 改完词表后热重载 |
| `/zh-cn capture on\|off` | 收集未翻译的界面文案，写入 `<agentDir>/omp-zh-missing.log` |

插件自身配置保存在 `<agentDir>/omp-zh.json`，不改动 `omp` 的 `config.yml`。环境变量 `OMP_ZH=0/1` 可临时覆盖总开关。

插件同时在 `omp` 的设置面板里注册了四个中文设置项（启用、范围、界面文案、缺词收集），可以直接在 `/settings` 里改。

## 源码补丁

词表按区域分文件放在 `patch/areas-<版本>/`，当前适配 **19.8.14**（32 个区域、2239 条、2698 处替换）。

```bash
python3 scripts/extract-chrome.py        # 从已安装 omp 的 src/ 重抽 chrome 候选并核对 cli.js 命中（维护词表用）
python3 scripts/extract-remaining.py     # 在已打补丁的 cli.js 上提取剩余未汉化候选（默认 --scope ui，可 --all / --table / --out）
python3 scripts/patch-omp.py dry-run     # 只报告每条词表的命中情况，不写文件
python3 scripts/patch-omp.py apply       # 应用：自动备份 dist/cli.js.bak-<版本>，写后冒烟 omp --version，失败自动还原
python3 scripts/patch-omp.py status      # 按区域统计：待替换 / 已应用 / 未命中
python3 scripts/audit-patch.py            # 词表审计：未命中、子串重叠、原始中文字节（只读）
python3 scripts/patch-omp.py restore     # 从备份还原原始文件
```

词表约定（初次建表候选由 `extract-chrome.py` 产出，后续增补由 `extract-remaining.py` 产出，人工整理成条目）：

- `from` 必须是 `dist/cli.js` 中的精确子串且带锚点：字段用 `label:"…"`、span 用 `t:"…"`、模板用反引号/`${` 锚定静态段。裸词会误伤标识符与数据值（实测 `t:"accent"` 是主题色表 `accent:"accent"` 的子串，曾导致主题崩溃），加载词表时会做碰撞审计；
- 中文一律写成 `\uXXXX` 转义（`patch-omp.py` 自动处理）：原始 bundle 是纯 ASCII，插入原始 UTF-8 后 bun 会对大文件按 latin1 解码，导致全部中文乱码——这是本工具最关键的一条约定；
- 加载时强校验：`from` 不得是 `to` 的子串；字段条目的 `to` 必须保留 `from` 的键名/引号包装；`from`/`to` 未转义反引号数量必须一致（模板内裸反引号会终止模板字符串）；
- 条目按 `from` 长度降序应用（先长后短，避免子串互相干扰）；重复应用幂等（已应用的条目自动跳过）。

升级 `omp` 后：`extract-chrome.py` 重抽候选 → `extract-remaining.py` 提取剩余未译 → 对照 `dry-run` 的未命中清单更新词表 → `audit-patch.py` 复核（未命中/重叠/转义）→ 重新 `apply`。备份按版本命名（`cli.js.bak-<版本>`），互不覆盖。

## 词表结构

```
catalog/
├── settings/            # 按设置面板标签页切片，文件名为 tab id
│   ├── appearance.json  # { "<setting.id>": ["中文标签", "中文描述"] }
│   ├── model.json
│   └── ...
├── ui.json              # tabs / leads / groups / options / exact / prefix / regex / span
└── commands.json        # { "<命令名>": "中文说明", "<命令名>:<子命令>": "中文说明" }
```

词表是纯数据，新增分片不用改代码。`src/i18n/catalog.ts` 会读取 `catalog/settings/` 下所有 `*.json` 并合并。

## 开发与校验

```bash
bun test                     # 引擎、词表结构、配置存储
bun scripts/coverage.ts       # 对照 18.22.2 设置清单，逐标签页报覆盖率
bun scripts/build-catalog.ts  # 合并快照 + 结构检查
bun scripts/extract-omp.ts <oh-my-pi 源码目录>  # 从上游源码重抽设置项与命令清单
```

`scripts/coverage.ts` 优先读运行时 registry，读不到就回退到 `scripts/snapshot/settings-18.22.2.json`（18.22.2 的离线快照），存在缺口时退出码为 1，适合放进 CI。

## 版本与兼容

**18.22.2 是实测基线，不是 `omp` 的硬性版本门槛。** `omp` 加载扩展时只做「import 模块 → 调用导出的工厂函数」，不读取也不校验 `package.json` 的 `engines` 字段，所以升级到更高版本后依然可以安装、依然会被加载。

真正决定汉化是否生效的，是下面三处上游接口是否还在。插件对每一处都做了防御式降级——接口变了只是那块区域退回英文，不会让 `omp` 启动失败：

| 上游变化 | 结果 |
| --- | --- |
| 新增设置项 / 命令 / 文案 | 照常工作；新条目显示英文（词表里没有对应 id），用 `capture` 收集后补词表即可 |
| 设置项 id 改名或删除 | 旧词条失效但不报错，`scripts/coverage.ts` 会把缺口逐条列出来 |
| `config/registry` 或设置项 `ui` 结构变化 | 设置面板退回英文（标签页名可能仍为中文，取决于下一行那个包） |
| `settings-defs` 模块迁移 | **已处理**：19.x 从 `@oh-my-pi/pi-tui/overlays/settings-defs` 迁至 `@oh-my-pi/pi-coding-agent/config/settings-defs`，插件按候选路径自动解析，18.x / 19.x 都能加载；若未来该模块再被移除，标签页名、导语、分组退回英文，设置条目本身仍是中文 |
| `BUILTIN_SLASH_COMMANDS_INTERNAL` 改名 | 命令说明退回英文，命令本身照常可用 |
| 根包不再导出 `Text` | 对话框、命令报告等界面文案退回英文 |
| 任一注入面在运行时抛异常 | 只有该区域降级，`/zh-cn status` 会显示「降级（上游接口不匹配）」，其余区域继续中文 |

升级 `omp` 后的自查顺序：

```bash
bun scripts/extract-omp.ts <oh-my-pi 源码目录>   # 重新抽取新版清单
bun scripts/coverage.ts                          # 看哪些 id 掉出了词表
```

再在 `omp` 里执行 `/zh-cn status` 看三块补丁的改写数量，必要时用 `/zh-cn capture on` 把漏掉的界面文案收集到 `<agentDir>/omp-zh-missing.log`。

反过来，若安装的是低于 18.22.2 的版本：插件不保证完全生效，同样靠上面两步自查。`omp` 不会因为版本不符而拒绝加载。

## 版本策略

- 词表按 18.22.2 的清单编写，`engines.omp` 声明 `>=18.22.2`；上游改动设置项或文案后，跑 `bun scripts/extract-omp.ts` 与 `bun scripts/coverage.ts` 就能看出缺口。
- 所有改写都记录还原点，`/zh-cn off` 会逐条还原，不会留下半汉化状态。

## 许可

MIT，见 `LICENSE`。
