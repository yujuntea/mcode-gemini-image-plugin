中文 | [English](README.en.md)

# Gemini 网页版生图（MiniMax Code 插件）

通过本机 Google Chrome 已登录的 Gemini 网页图片工作台（`gemini.google.com/image`，Nano Banana 3）生成海报、插画、文章配图、横幅、信息图等各类图片，也可以基于参考图局部改图。**消耗 Google 账号的 Gemini 生图额度，不调用付费 Gemini API，不需要 API Key。**

> 非 Google 官方出品的社区插件。Gemini 为 Google 商标，使用时请遵守 Google 的服务条款与账号额度规则。

## 能帮你做什么

适用场景很日常：做活动海报、给文章或 PPT 画配图、生成横幅主视觉、画知识/概念信息图，或者对一张已有的图改字、改数字、换细节。

它解决的是「想用 Gemini 网页版额度直接出图，又不想在浏览器里一步步手动点」的问题：插件把「打开工作台 → 选比例提交 → 排队续等 → 取回高清无损原图」固化为**三段 `run_code` 脚本模板**（三段共用一个很短的共享加载块，改 `STAGE = 1/2/3`；参考图局部改图复用第 1 段，传 `refImagePath` 即进入改图模式）。主生图链路只需 3 次脚本调用（另含文字核对与收尾），不用二十多次手动工具往返。包内同时内置了一个可选的公众号封面裁剪输出模式（`mode: "wechat"`）。

## 直接复制示例

- 「用 Gemini 画一张秋日露营主题的横版海报，暖色调插画风，主标题『去山野』、副标题『周末露营计划』，原图输出，文件名前缀用 poster」
- 「用 Gemini 画一张『手冲咖啡三步法』知识信息图，浅色简洁背景，三个步骤各有一句简短中文标题和一个简单小图标，排版清爽、中文无错字，用 raw 模式只要原图、不要裁切」
- 「用 Gemini 给一篇讲城市骑行的文章配一张 16:9 的电影感光影横幅插图，画面里不要文字，用 raw 模式原图输出并存到 images/ 目录」
- 紧接刚出图的同一对话发：「保持上一张海报的版式和配色不变，只把副标题改成『春季特惠』，其它都不要动」
- 改本地已有图片文件时给出绝对路径（Agent 只使用当前图片流程已记录或你明确指定的 Gemini 工作台标签页 `tabId`，不会按 Gemini 网址从标签组里随便挑一个标签；显式指定的 `tabId` 视为你授权的标签，参考图改图只留在当前 Gemini 对话、绝不跳转该标签页；改图复用同一个共享加载块（`STAGE = 1` 并传 `refImagePath` 即进入参考图改图模式），在准备与挂载参考图前一刻都会校验页面仍在 `https://gemini.google.com` 且目标文件控件有效，不符则中止不上传；参考图模式沿用页面当前比例，需要特定比例就在指令里写明）：「用 Gemini 修改本地图片 `/path/to/poster.png`：把右上角的日期从 6 月改成 7 月，其它元素保持不变，用 raw 模式原图保存」

## 输出模式与产物文件

所有模式都会先落一张 Gemini 的**无损原图 PNG**（实测通常为 1344×756）。文件名前缀 `prefix` 默认是 `"cover"`（沿用了早期封面场景的命名），普通海报/插画可以让 Agent 传 `prefix`（例如 `"poster"`），原图文件名就是 `poster.png`（只有 `wechat` 模式才会额外产出 `poster.jpg` 等 JPG）。**输出文件名不会被静默覆盖**：目标目录里已有同名文件时，整组输出自动改用 `-N` 后缀（例如 `cover-1.png`、`cover-1.jpg`、`cover-1_900x383.jpg`），并把**实际路径**返回在第 3 段的 `result.files` 里，后续插图流程一律以这些实际路径为准；只有你明确要求覆盖时，Agent 才会传 `overwrite: true`，且脚本拒绝覆盖符号链接或非普通文件。

| `mode` 取值 | 在 `outDir` 下生成的文件（以前缀 `cover` 为例） | 适用场景 |
|---|---|---|
| `raw` | 仅 `cover.png` | 海报、插画、横幅、普通配图/信息图——原图落盘，不裁切。 |
| `wechat`（**脚本参数缺省值**，公众号封面专用） | `cover.png`、`cover.jpg`、`cover_900x383.jpg` | 额外居中裁成公众号 2.35:1 比例：`cover.jpg` 宽 2400（通常 2400×1021）供公众号封面用，`cover_900x383.jpg` 为 900×383。 |

**注意缺省值**：因为脚本里 `mode` 参数的缺省值是 `"wechat"`，**做普通图片只要原图时，记得在指令里说「原图输出」或「用 raw 模式」**，Agent 就会传 `mode: "raw"`。生成落盘后，Agent 会按技能要求先核对图片文字与构图/裁切安全区，有错字可接着局部改图。

## 依赖一览（安装前必读）

本插件是**纯 Skill 脚本型插件**：包本身不内置浏览器控制服务，也不会自动安装它。三段脚本直接调用的 `mcp__mcode-browser__*` 工具来自 MCode 官方插件**「浏览器扩展」（`mcode-browser`）**。如果没装这个官方插件、或它对应的 Chrome 扩展没连上，本插件的脚本**无法运行**。

| 依赖 | 是否必需 | 作用 | 准备方式 |
|---|---|---|---|
| MCode 官方插件**「浏览器扩展」（`mcode-browser`）** | **必需（硬依赖）** | 提供 `mcp__mcode-browser__*` 工具（标签组管理、打开网页、输入、点击、`evaluate`、传文件 `attach_files` 等） | 见下方第 1 步 |
| **Google Chrome（≥ 116）** + **MiniMax Code 浏览器扩展** + 已登录的 **Gemini** | **必需** | 真正在你自己已登录的 Chrome 里打开 Gemini 页面生图 | 见下方第 2 步 |
| **MiniMax Code 桌面端本地会话**（macOS / Linux / Windows，需可执行 Python 的本地终端与可写工作区） | **必需（运行环境）** | 脚本运行与临时文件存放 | 在桌面端本地对话使用（不支持云端沙箱或纯 CLI 无桌面会话）；第 3 段命令经宿主 bash 工具以 POSIX 双引号转义（`shQuote`）执行，宿主须能提供 POSIX 兼容 shell（Windows 上直接走原生 PowerShell/cmd 不满足条件）；目前仅 macOS 做过端到端实测 |
| **Python 3（`python3` 或 `python`）与 Pillow** | **必需** | 本地解码图片与可选的裁剪（无需装任何 npm 包） | 见下方第 3 步 |
| 模型看图能力，或 `mcode-tools` 的 `describe_images` 连接器 | 可选（仅文字核对用） | 核对图内文字有没有画错 | 模型能看图就直接核对，或经你明确同意后由连接器核对、或人工查看；不影响图片生成本身 |
| 宿主工具注册表 `<activeDataDir>/mcp-runtime-names.json` | **必需（工具绑定核验）** | 第 1/2/3 段共用 `scripts/common.js` 里同一份绑定解析（不再有三份副本），读取**当前会话 activeDataDir** 下的官方 `mcode-browser` 插件条目，核验当前会话工具前缀确属官方浏览器插件 | activeDataDir 优先取宿主渲染的 `{{DATA_DIR}}` 占位符值（若宿主在加载技能正文时替换了它），否则从宿主注入 bash PATH 的 `<dataDir>/bin/hosts/<host-id>` 推导。**2027-01-01 本机 macOS 桌面客户端实测**：`skill` 返回的 `Location:` 为纯绝对路径，技能正文里的 `{{DATA_DIR}}` 在加载时仍是字面量（未被渲染），加载块按未渲染分支传空 hint，由 PATH 推导出 activeDataDir 并成功通过官方注册表核验（真实执行第 2 段加载块越过 `tool_binding`，对假 tabId 返回 `tab_missing`）。无法唯一确定 activeDataDir（`active_data_dir_unknown`／`active_data_dir_ambiguous`）或该注册表读不到（`registry_unreadable`）时以 `tool_binding` 零浏览器调用拒绝，绝不回退其它配置目录或默认 `~/.minimax` 注册表，错误文案 `probed registry file` 给出实际探测路径（目录未知时写 `<activeDataDir>/mcp-runtime-names.json`） |

## 详细安装与准备步骤（先装依赖）

### 第 1 步：在 MCode 安装官方插件「浏览器扩展」（`mcode-browser`）

1. 打开 MiniMax Code 的**插件市场**，搜索**「浏览器扩展」**（插件机器名为 `mcode-browser`，MiniMax 官方提供），点安装并确认已启用。注意：这一步装的是 MCode 插件本体；**设置 → 浏览器 → 浏览器扩展** 页面管的是下一步的 Chrome 扩展。
2. 装好后，MCode 会提供**「打开浏览器设置」**入口（对应官方插件的 `postInstall` 引导）；点它或手动进入 **设置 → 浏览器 → 浏览器扩展**，接着做第 2 步。
3. 在插件管理列表确认**「浏览器扩展」**处于**已启用**状态。如果你本机还装过本地开发版的 `mcode-browser`，建议只留官方市场版启用、把开发版停用——脚本会在运行时解析唯一的 `mcode-browser` 绑定，并依据**当前会话 activeDataDir** 下的宿主注册表 `<activeDataDir>/mcp-runtime-names.json` 核验其属于官方 `mcode-browser` 插件（支持宿主自身的 `_2` 等冲突后缀别名段；相似名称的非官方前缀或未在官方条目下的后缀会被拒绝）。activeDataDir 取宿主渲染的 `{{DATA_DIR}}`（若已渲染），否则从宿主注入 bash PATH 的 `<dataDir>/bin/hosts/<host-id>` 推导（2027-01-01 桌面端实测为未渲染、走 PATH 推导并通过绑定）；无法唯一确定数据目录时拒绝，绝不拿默认 `~/.minimax` 或其它配置目录的注册表代替。缺失绑定、同时注册多份绑定、缺少 `evaluate` 工具、未通过官方注册表核验，或读不到当前 activeDataDir 注册表时，都会报告 `tool_binding` 且不做任何浏览器调用，错误文案中的 `probed registry file` 给出实际探测的完整路径。

### 第 2 步：在 Chrome 里安装并连上 MiniMax Code 浏览器扩展

官方「浏览器扩展」插件是本机连接桥，真正在浏览器里执行动作的是 Chrome 里的 **MiniMax Code 浏览器扩展**（两个是一套的，缺一不可）：

1. **安装浏览器扩展**：在 MCode **设置 → 浏览器 → 浏览器扩展** 按页面指引安装对应扩展；也可以直接去 Chrome 应用商店安装 **MiniMax Code**：`https://chromewebstore.google.com/detail/minimax-code/dikdibhbmegbieeigjacifcjdockofko`（要求 Chrome **116** 及以上版本）。
   - **如果 Chrome 商店打不开**（例如网络受限）：在同一个 MCode **设置 → 浏览器 → 浏览器扩展** 页面点**「手动安装」**，按指引下载离线包安装。
   - **如果装了但被关掉了**：在 Chrome 地址栏打开 `chrome://extensions`，把 MiniMax Code 的开关打开（MCode 设置页里也有「去开启」按钮）。
2. **确认已连接**：看 Chrome 工具栏上的 MiniMax Code 扩展图标，必须显示绿色 **`ON`** 徽标才算连上本机程序。刚装完或刚开启时等约 30 秒再试。
3. **本地会话直接连**：本插件在桌面端本地会话中通过本地桥接（local bridge）驱动 Chrome 扩展，不走云端审批链路，因此首次访问 `gemini.google.com` 不会弹「域名授权确认」框；装好并确认工具栏图标显示绿色 **`ON`** 后，直接进入下一步即可。
4. **登录 Gemini**：在这个 Chrome 里打开 `https://gemini.google.com` 登录你自己的 Google 账号（免费账号或 Google AI Plus/Pro 订阅均可，生图额度以 Google 官方规则为准）。界面语言**中文、英文均可**（脚本对输入框、宽高比、发送、停止、参考图 `alt` 都做了中英双匹配；2026-12-29 已在英文界面实测三段生图与局部改图全流程通过）。首次建议手动确认 `https://gemini.google.com/image` 能正常打开并生图。

### 第 3 步：准备 Python 3 与 Pillow

仅用于本地图片解码和可选裁剪，无需安装任何 npm 包。请确认 Agent 可调用的 Python 3（`python3`，Windows 上通常是 `python`）带 Pillow：

`-I` 让解释器忽略当前目录、`PYTHONPATH` 与用户 site-packages，因此工作区里的同名 `PIL.py`／`json.py` 不会被当成依赖，也**不需要**把任何目录（包括共享的 `/tmp`）当作可信目录，直接在当前目录运行即可。若 Pillow 装在用户 site-packages 里（`-I` 会连它一起禁用），用下面这种显式追加用户 site 的写法（仍在 `-I` 下，当前目录依旧不参与导入）：`python3 -I -c "import site,sys; sys.path.append(site.getusersitepackages()); import PIL; print(sys.executable, PIL.__version__)"`。不要去掉 `-I` 之后在工作区根目录执行。

```bash
python3 -I -c "import sys, PIL; print(sys.executable, PIL.__version__)"
# 若报 ModuleNotFoundError，用同一个 python3 安装（-I 同样排除当前目录，可在任意目录执行）：
python3 -I -m pip install Pillow
```

Windows 上把上面两条命令里的 `python3` 换成 `python`；两条命令都带 `-I`，当前目录、`PYTHONPATH` 与用户 site-packages 都不参与导入，所以**不需要** `cd` 到 `/tmp`、`%TEMP%` 等任何目录——不要把共享临时目录当成可信目录。

- **若 pip 报 `externally-managed-environment`**（如 Homebrew Python 受 PEP 668 保护）：用 `python3 -I -m venv <目录>` 建虚拟环境，并用该环境解释器以 `-I -m pip install Pillow` 安装（与第 3 段同一隔离口径，工作区同名模块不可能被导入），然后把该虚拟环境的 `bin`（Windows 为 `Scripts`）目录加进 Agent 的 `PATH`，或改用 python.org 官方安装版。第 3 段先用 `python3 -I --version` 探测解释器能否启动；探测通过后若 `--init` 报缺 Pillow／无法启动才回退探测 `python -I --version` 并重试（工具层拒绝/审批取消是终止状态：不换解释器，只按实际观测到的残留以 `cleanupFailed` 上报，回退探测被拒时停在 `interpreter_probe`、绝不伪造残留；两者都不可启动时工作区零写文件）。包装脚本与子进程一律以 `-I` 隔离启动，并在启动后显式追加用户 site-packages 以兼容装在那里的 Pillow。运行器 `--init` 用同目录 0600 独占临时文件 + `os.replace` 原子写状态文件（拒绝符号链接、硬链接与非普通文件），`--run`/`--cleanup` 把状态句柄绑定到本轮 `--init-dir`，被换成他轮有效句柄时拒绝删除并保留两边目录；非法的 `--init-dir`（空值、非十六进制、非 UTF-8 或缺 `=<hex>` 的裸 `--init-dir`）同样 fail-closed（6 退出 + `residual`，不删任何文件），回退探测被拒时仍用已启动运行器的解释器执行 `--cleanup`。
- **多 Python 解释器问题**：macOS 常有 `/usr/bin/python3` 与 Homebrew/官网安装版等多个 `python3`；Windows 上通常只有 `python`。如果你在终端里能 import Pillow、插件里却报缺模块，多半是 Agent 进程解析到了另一个解释器，告诉 Agent 用哪个解释器路径即可。

### 第 4 步：一句话自检依赖是否就绪（可选，不生图）

在桌面端对话里把下面这句发给 Agent，一次性检查官方插件、Chrome 连接和 Pillow（不会触发任何生图）：

> 「帮我检查 MCode 官方「浏览器扩展」(`mcode-browser`) 插件是否启用、我的 Chrome 浏览器扩展能否连上，并用 `python3 -I -c 'import PIL'`（Windows 上用 `python -I -c "import PIL"`；任意目录执行即可，`-I` 下当前目录不参与导入）检查 Pillow 是否可用，只检查不生图。」

## 安装本插件（Gemini 生图）

确认上面第 1、2 步的官方「浏览器扩展」插件与 Chrome 扩展已就绪后，再安装本插件：

- **方式一 · 从 Git 仓库导入**：MiniMax Code 插件市场 →「创建」→「从 Git 仓库导入」→ 粘贴 `https://github.com/yujuntea/mcode-gemini-image-plugin/tree/us/plugin`（或在仓库地址 `https://github.com/yujuntea/mcode-gemini-image-plugin` 上指定 `us` 分支并把子目录填为 `plugin`；插件包位于仓库的 `plugin/` 子目录，仓库根目录的 `tests/` 与 `.github/` 只做上游 CI 自检，不随插件包分发）。**必须使用 `us` 分支**：仓库默认分支 `main` 是另一套旧版双语包（v1.2.7），不含本页描述的输出组锁、防静默覆盖等修复。
- **方式二 · 本地目录安装**：用 `git clone -b us https://github.com/yujuntea/mcode-gemini-image-plugin.git` 克隆 `us` 分支（已克隆则先 `git checkout us`；不要使用默认的 `main` 分支；不用 git 时在 GitHub 切到 `us` 分支后下载 ZIP），然后只把 `plugin/` 子目录里的内容复制为 `~/.minimax/plugins/gemini-image/`（即 `cp -R plugin/. ~/.minimax/plugins/gemini-image/`），确保入口文件位于 `~/.minimax/plugins/gemini-image/.minimax-plugin/plugin.json`（不要把整个仓库根目录或多余的 `plugin` 目录层复制进去，也不要放进 `tests/`、`.github/`）。MiniMax Code 会自动扫描识别并默认启用（来源显示本地/个人）。若当前会话里还没出现 `gemini-image:gemini-image` 技能，新开一个会话或在插件管理面板确认 `gemini-image` 已启用即可。
- **装完核对分支**：安装后打开 `~/.minimax/plugins/gemini-image/.minimax-plugin/plugin.json`，确认 `version` 为 `1.2.20` 且 `displayName` 为纯英文 `Gemini Image Generator`；若显示 `1.2.7` 或中英双语展示字段，说明装到了默认 `main` 分支，请改用上面的方式二重装（方式一导入若在该路径找不到，到插件管理面板查看 `gemini-image` 的版本与来源；显示 `1.2.7` 或中英双语即装错分支）。
- 在桌面客户端导入或本地安装后默认启用，无需额外设置；本插件只适用于桌面端本地会话（macOS / Linux / Windows；其中仅 macOS 做过端到端实测），不需要连接任何 App 或填写 API Key。

## 工作原理

阶段脚本位于已安装的 `skills/gemini-image/scripts/`（共享的 `common.js` 与 `stage1.js`／`stage2.js`／`stage3.js`）；`skills/gemini-image/SKILL.md` 只保留**一个**共享加载块（三段共用，改 `STAGE = 1/2/3`），Agent 按技能加载时的 `Location:` 值作为必传的结构化输入 `inputs.skillLocation` 找到本技能目录：加载块在**任何 `tools.read` 之前**严格解析该值（只接受绝对文件系统路径（POSIX `/…` 或 Windows 盘符）以及主机为空／`localhost` 的 `file://`／`files://` URI。**URI 形式**会拒绝 query/fragment、无法解码的百分号、解码后出现的 `..` 段（含 `%2e%2e`）、控制字符/NUL、单斜杠 `file:/` 形式以及非绝对结果；**绝对文件系统路径**只拒绝控制字符/NUL、非绝对路径（如相对路径）以及**字面** `..` 段——字面 `%2e%2e` 目录名、`?`、`#`、`%ZZ` 在文件系统路径中是合法文件名字符、不构成穿越，按字面处理且**不拒绝**）（边界补充：前导 `//`（UNC 形式，如 `//server/share/…`）不被接受，仅接受单斜杠开头的 POSIX 绝对路径或 Windows 盘符；URI 形式的 query/fragment 检查在**百分号解码之前**执行，因此 `%3F`／`%23` 解码后是字面 `?`／`#` 字符，按字面处理并放行），读取 `SKILL.md` 与六个已安装脚本（`common.js`、`stage1..3.js`、`stage3_runner.py`、`cover_tools.py`，分页读取）并对每个脚本做内嵌 SHA-256 完整性校验（`\r\n` 归一为 `\n`、UTF-8 字节，替换 `DATA_DIR` 前完成）后才通过 `run_code` 执行；**信任模型**：认证来源是宿主加载的 SKILL.md 正文里内嵌的六个脚本 SHA-256（被执行字节必须与发布版逐字节一致，校验在拼装与执行之前完成）；`inputs.skillLocation` **只用于定位**，**不是认证来源**；同目录 `SKILL.md` frontmatter `name` 检查（`__verifySkillHome`）**仅是一致性检查、不是认证来源**。**不做根白名单**：绝不把技能目录与 `<activeDataDir>/plugins/`、`<activeDataDir>/skills/` 或 `<activeDataDir>/v2/plugin-cache/official/` 比对，也不因目录位置拒绝。加载块把解析后的技能目录作为新输入 `skillDir` 传给阶段脚本（加载块本身绝不调 bash）；三阶段共用的 `common.js` 绑定解析在同一次 Python 探测中用 `os.path.realpath` 解析 `inputs.skillDir`（探测内部使用规范化路径，不把它返回给调用方，也不出现在任何错误文案中），无法解析或结果不是目录时以 `stage: "tool_binding"`、`code: "skill_dir_unresolved"` 固定文案 fail-closed（零浏览器调用、零文件写入、零执行），成功则用规范化目录覆盖第 3 段 `inputs.runnerPath`。第 2 段可选 `inputs.maxWaitMs`（正有限毫秒，超过 280000 封顶为 280000，非法值回退默认 280000）。所有失败都是结构化返回而不抛异常：路径类返回 `stage: "validate"`，读不到/截断/完整性不符/名称不符返回 `stage: "load_failed"`（`code` 取 `script_read_failed`／`script_incomplete`／`script_integrity`／`skill_name_mismatch`），绝不进入阶段脚本、不回显原始路径或工具文本（不再把十几万字符的脚本逐字转录；内部通过 `tools["mcp__mcode-browser__evaluate"]` 等方括号形式调用官方「浏览器扩展」插件的工具）。各阶段的长篇错误返回说明放在 `references/return-values.zh.md`／`return-values.en.md`，只在需要时读取；维护回归测试留在上游仓库根目录 `tests/regression_test.py`，由 `.github/workflows/regression.yml` 运行（不在 `plugin/` 插件包内，不随插件包分发）。插件**从不自己开标签**：`inputs.tabId` 必传（正整数，调用方授权标签）；缺失或非正整数时第 1 段在任何 bash／浏览器调用、文件写入与参考图校验之前返回 `stage: "tab_required"`，调用方需用宿主自己的浏览器工具打开 Gemini 工作台标签后传入其 id；插件从不调用 `group_status`／`tab_open`，不新建或复用标签，也不触碰任何标签组保留状态。

1. **提交**：**跑之前必须先有你的明确授权**（`sendConfirmed: true`）；未授权时脚本在**任何浏览器调用之前**就停在 `await_send_confirm`（不开标签、不往页面写提示词、不发送），只回报目标站点、提示词摘要与「将消耗一次生图额度」，由 Agent 向你说明并取得确认后再跑。已授权时：**`inputs.tabId` 必传**（正整数，调用方授权标签；本插件从不自己开标签——请用宿主自己的浏览器工具打开 Gemini 工作台标签后传入其 id；缺失或非正整数时在任何 bash／浏览器调用、文件写入与参考图校验之前返回 `stage: "tab_required"`；插件从不调用 `group_status`／`tab_open`，不新建或复用标签，也不触碰任何标签组保留状态）。普通生成先做未发送草稿检查再 `goto` 工作台；旧版的串行确认与保留组输入已移除，传入也会被忽略 → 确认页面在 `gemini.google.com` 后，在**同一次页面表达式内**校验来源、定位 Gemini 提示框并写入提示词（读回不一致就中止，绝不写进任意文本框）→ 保存已有图片基线、选指定宽高比（默认 `16:9`）→ 在页面表达式内直接点击发送按钮并做有界提交确认（没有替代发送路径）→ 立即返回（约 10–20 秒）。`aspectRatio` 支持传 `1:1` 等比例字符串，但除 `16:9`（已实测端到端通过）外，其它比例能否选中取决于当前 Gemini 菜单文案，建议核对出图尺寸。
2. **等图（幂等可续等）**：每次在页面内短轮询（单次 `evaluate` 不超过 18 秒且不超过剩余预算，剩余不足 1 秒不再发 `evaluate`），拿到新图后用 `<canvas>` 转为 PNG dataURL；解码同样受剩余预算约束，并在解码前后完整复核候选（同一新回复根、同一图片对象、仍是该根最后一张合格图、`complete` 与自然尺寸均合格），还会比对会话键 `window.__geminiSessionKey`（同源切换对话等异常路径变化返回 `attribution_unverified`／`conversation_switched`，不写画布、不自动视觉核对）。排队慢时原样重跑本段续等，**不会重复发送提示词、不会重复消耗生图额度**。
3. **取图与落盘**：按约 5.8 万字符分片把 base64 读回本机（每片都核对本轮 `genId`，标识变化即拒绝落盘），写进 `tempfile.mkdtemp()` 建的 **0700 私有临时目录**后调用包内 `skills/gemini-image/scripts/cover_tools.py` 解码保存无损 PNG（只有 `wechat` 模式才额外裁 2.35:1 的 JPG）。包装脚本与子进程（`-I -c` 引导）**一律以 `python3 -I`／`python -I` 隔离模式启动**：脚本目录、当前目录、`PYTHONPATH` 与用户 site-packages 在启动阶段全部被忽略，因此**工作区里的同名模块（`json.py`、`PIL.py`、`os.py`、`sitecustomize.py`／`usercustomize.py` 等）完全不会被执行**；启动后由包装脚本显式把 `site.getusersitepackages()` 追加进 `sys.path`（排除工作区本身）以导入装在那里的 Pillow。写任何工作区文件之前先用 `python3 -I --version` 探测可启动解释器，两者都不可启动时零写文件；所有提前返回路径都会调用 `--cleanup` 清理私有目录、状态文件与配置，清理失败会以 `residual:` 汇总上报为 `cleanupFailed: true`（`--init` 回执缺少私有目录句柄而无法清理时同样报 `cleanupFailed: true` 并提示手动清理）；运行器 `--run` 只接受位于已核验私有目录内、名为 `run_config.json` 的普通单链接文件；解码子进程超时 240 秒时先 `SIGTERM` 给 10 秒宽限期、仍不退出再 `kill`，随后父进程读取私有目录内 `out_plan.json` 日志、按 (dev,ino) 身份清理未提交占位与 `.part` 临时文件（不按文件名），回执在既有 `{ok:false, error:"decode timed out after 240s"}` 上追加 `partial`／`files`／`residual` 并以 7 退出；`cover_tools` 临时文件身份不符时保留现场并报固定 `residualTemp`。若 `tools.bash` 回执为后台任务（`data.status: "background"`），本段返回 `pending: true` 与 `stage: "runner_pending"`（带 `taskId`、`stateFile`、`interpreter`、`resumeHint`，只报告已观察残留、不并行清理、也不当成失败）；等后台任务确认结束后，把 `inputs.resumeInit = { taskId, stateFile, interpreter, tmpDir, tmpB64 }` 回传第 3 段用数据续跑（原 `taskId` 必传且经 `tools.task_query` 复核；校验不过走绑定清理，清理失败返回 `resume_cleanup_failed` 且绝不重新 init；`resumeInit` 不合法或无法查询任务返回 `resume_unverified`）。**未确认后台任务结束前不要重跑第 3 段**，否则会遗留旧的私有目录。若 `tools.bash` 本身抛异常或整个 `run_code` 被超时杀掉，仍可能残留这些文件，手动删除后重跑即可。
4. **局部改图**（改错字、改数字/配色）：复用同一个共享加载块（阶段脚本在包内 `scripts/`，`STAGE = 1`）并加传 `refImagePath` 即进入参考图改图模式（不再有单独的改图代码块）；传入正整数 `tabId`（必传）后它是调用方授权标签——**绝不 `goto`**，只留在当前 Gemini 对话（插件从不调用 `group_status`／`tab_open`，也不触碰任何标签组保留状态；缺失或非正整数时在任何 bash／浏览器调用、文件写入与参考图校验之前返回 `tab_required`）；先校验页面来源为 `https://gemini.google.com` 并给目标图片 `input` 打本轮唯一标记，快照按专属标记定位文件控件，在 `attach_files` 前一刻再次复核来源域名与文件控件仍在且可见，只认按官方回执行结构严格匹配的回执（首行的 ref 是本轮控件、`- 路径` 行精确等于本轮实际上传的私有快照路径（Python 用单文件描述符且不跟随末级符号链接打开并校验为普通文件、不超过 50 MiB，超限报 `too_large`，校验后写入 0700 私有目录的 0600 独占快照，原路径验证后被替换也不改变外发内容，保留到预览与提交确认结束后由统一收尾清理（清理失败报 `snapshotCleanupFailed`）；注意上传的是名为 `ref.<扩展名>`（如 `ref.png`）的私有快照，因此 Gemini 页面附件与回执里显示的文件名是 `ref.<扩展名>` 而不是你的原文件名）、状态行不含 `unconfirmed`），并在具备明确输入区语义的容器内确认新的参考图预览后才写提示词并发出改图指令（上传前要求：提示框可定位、上传控件与提示框同处一个显式输入区、且输入区为空——已有未发送草稿或附件时直接停在 `composer_not_empty`／`upload_area`，零上传；上传被拒或结果未知只返回固定 `reason` 原因码，不回显页面 URL、标题或工具原始文本；确认后的预览以本轮 token 绑定同一元素身份，发送前如果预览被替换或消失一律停在 `preview_lost`，附件按上传前基线做差分——输入区旁又出现未获准的附件（包括预览同容器内独立的纯文本文件卡片）一律停在 `attachment_set`，两者都不会点击发送；上传控件 DOM 恢复失败时任何非成功恢复结果都在预览/写入/发送前以 `upload_restore` 停手；所有返回分支带 `promptWritten` 三态：`false` 未写入、`true` 已写入、`null` 未知；写入提示词前也先检查额外附件并在发现时以 `attachment_set`／`promptWritten: false` 停手，`attach_files` 前复核私有快照 size/SHA-256（不符报 `pre_attach_check`／`snapshot_changed`），上传 DOM 恢复前发现未释放句柄或异轮标记停在 `upload_restore_pending`（`domRestoreFailed: true`），恢复句柄不属于本轮报 `foreign_handle`（映射 `upload_restore`）），随后接第 2、3 段取图落盘（用返回的 `genId` 与 Gemini 域名检查防止拿错图/读错页）。想保留上一版可改 `prefix` 或先备份旧文件（支持 `-poster` 这类连字符开头的前缀）。

内置护栏：**输出安全**——`cover_tools.py` 按每个最终目标文件名（含 `-N` 后缀与派生 JPG）各持一把 OS 锁，普通写入与 `--overwrite` 不能交错，锁文件从不截断／写入／删除（输出目录会留下隐藏的 `.gemini-cover-*.lock`，确认没有写入时可安全删除），锁名先做 Unicode NFC 归一与大小写归一（`cover.png`／`Cover.png`、NFC/NFD 变体前缀共享同一把锁），硬链接或符号链接锁直接拒绝，占位文件提交前复核 inode（被其它任务替换则拒绝写入）；`--overwrite` 在规划时快照目标类型/身份/权限并在提交前复核，目标变成符号链接或另一文件即拒绝、绝不从它复制权限，规划后目标权限位被改变（如被其它进程收紧）同样拒绝覆盖；**草稿与预览保护**——复用显式标签前检查输入区内的未发送文字或任意待发送附件（任意 `input[type=file]` 已选中的文件（含 PDF 等）、任意大小图片、输入区内的文件卡片元素；`composer_check`／`composer_not_empty`），参考图预览绑定本轮 token 的元素身份，替换/消失即 `preview_lost`，多出附件（新增图片、文件控件文件或文件卡片，含预览同容器内独立的纯文本文件卡片）即 `attachment_set`；**归属**——点击前只记录页面已有稳定回复根（`__geminiPreClickStable`，不做任何 DOM 打标记）；第 2 段每轮枚举点击前与提交前基线之后**全部新增的最外层稳定回复根**（包括还没出图的回复根），多于 1 个即终止并报 `attribution_unverified`／`ambiguous_replies`，恰好 1 个才接受该根内的新图（`attribution_unverified`／`unconfirmed_reply` 用于点击前基线缺失或候选无法归属，均需人工查看），工具错误文本不回显只回固定 `detail`，页面原生 JS 对话框（`JS_DIALOG`）返回 `needs_human`／`dialog` 且不回显对话框文本、不自动接受；**未获明确授权连标签都不开**（`await_send_confirm` 在任何浏览器调用之前返回）；提交结果分三态——确认已发送、页面明确未点击（`send_button_missing`／`tab_busy`／`type` 等，未点击、无任何回退发送路径）、以及**结果未知**（`send_unknown` 或发送/验证期间的 `terminal`：保留 `submitState: "unknown"`、发送前基线与 `genId`，不二次点击、不声称未扣额度，先核实页面）；**插件从不自己开标签**：`inputs.tabId` 必传（正整数）；缺失或非正整数时在任何 bash／浏览器调用、文件写入与参考图校验之前返回 `tab_required`（零工具调用、零写入；调用方需自行打开 Gemini 工作台标签后传入其 id）；每次浏览器调用都带本轮 `browser` 绑定，Chrome/Edge 交错任务不会串号；第 2、3 段**必须传本轮 `genId`**，轮询开始与写回画布前都核对页面标识，且候选图必须位于本轮提交后新增的模型回复容器内（`alt` 含 `AI generated`／`AI 生成` 只作归属标签，单独不成立），长边 ≥800 像素（竖版 756×1344 也能取回），归属不明时继续等待并返回 `attribution: "unverified"` 交人工核对；提示词已发出但比例没选上会明确报 `ratioOk: false` 并禁止盲目重发；直接页内点击只在已确认输入区内匹配唯一的发送按钮（`发送`／`发送消息`／`Send`／`Send message`，跳过禁用项），绝不点击 `Send feedback` 诱饵；来源不符只回 `location.origin`，不回完整网址。发送按钮只在已确认输入区内唯一匹配（多个同名即 `send_ambiguous` 且不点击）；复用标签已有生成在跑时报 `tab_busy` 并保留原 `genId`／基线／缓存（分两段：**写入前／上传前**零副作用、不返回 `genId`、可稍后重试；**发送前**已写入提示词（`promptWritten: true`），`baselineReady`／`genId` 区分准备阶段与点击前复查，**不得直接续跑第 2 段**，按 `promptWritten`／`referenceAttached`／`baselineReady`／`genId` 判断恢复方式，只有确认旧基线未被替换才用旧 `genId` 续等）；工具拒绝、用户拒绝、禁止重试或回执带 `JS_DIALOG` 协议前缀统一归为 `terminal`/`needs_human` 并停止后续页面操作；第 1 段返回带 `promptWritten`（`false`／`true`／`null` 三态）、`referenceAttached`、`previewOk`，不能仅凭 `stage` 宣称零副作用；上传控件 DOM 恢复失败报 `upload_restore` 与 `domRestoreFailed`；参考图快照创建失败且删不掉时报 `snapshotCleanupFailed`；`--overwrite` 规划后权限位变化亦拒绝覆盖。`SKILL.md` 里另附了一段公众号封面的提示词写法参考，画其它类型的图直接用你自己的画面描述即可。

### 可选：公众号封面模式（`mode: "wechat"`）

这一小节只针对写公众号的用户，普通生图可以忽略：

- `wechat` 模式会额外产出 2.35:1 居中裁切图，提示词写法上通常讲究「中间横向安全带」（`SKILL.md` 里预置的封面提示词模板只是其中一种卡片排版参考，可自由替换）。
- 若要把封面插入 `article.md`，图片目录建议用该 `article.md` 同级下的 `images/`，Agent 会按第 3 段实际生成的封面 JPG 路径计算相对 `article.md` 的链接并插入到 `# 一级标题` 下一行（默认前缀 `cover` 时为 `images/cover.jpg`；自定义前缀如 `poster` 时自动变为 `images/poster.jpg`，不写死固定文件名）。

## 常见问题与排查

- **找不到 `mcp__mcode-browser__*` 工具，或报 `NEEDS_HUMAN` /「扩展已安装，但还没连上本机程序」**：先检查 MCode 官方「浏览器扩展」插件是否已启用（若同时存在带 `_2` 后缀的另一组同名工具，把本地开发版停用）；再检查 Chrome 是否已打开、MiniMax Code 扩展是否在 `chrome://extensions` 里开启且工具栏图标显示绿色 **`ON`**。刚装好或刚开启时等约 30 秒再让 Agent 重试；报 `NEEDS_HUMAN (install_extension)` 表示还没装 Chrome 扩展，报 `NEEDS_HUMAN (enable_extension)` 表示扩展开关被关掉了。
- **排队久 / 返回 `pending: true`**：Gemini 高峰排队可能超过 4 分钟。第 2 段单次最多等约 280 秒，没等到会返回 `pending: true`，Agent 原样重跑第 2 段即可续等；不要因为慢就手动重跑第 1 段。
- **图里的文字或数字写错了**：优先在**同一个对话**里发局部改图指令（如「只把右上角的 6 月改成 7 月，其它完全不变」），比整张重抽稳定。
- **报 `baseline __geminiBaseSrcs missing` 或 `genId mismatch`**：多半是生成途中页面被刷新/跳转，或标签页被别的任务复用。让 Agent 按页面实际状态重新走流程即可，不会拿页面旧图充数。
- **返回 `await_send_confirm` 或 `send_unknown`**：`await_send_confirm` 表示脚本在**任何浏览器调用之前**就停下了——尚未开页、写入提示词、选比例或保存基线，什么都没留下；需要你确认目标与额度后由 Agent 带 `sendConfirmed: true` 从头重跑提交阶段；`send_unknown` 表示点击是否生效**未知**（超时／断连／结果无法解析），脚本保留发送前基线与 `genId`、不会二次点击，也**不会声称未扣额度**——此时应先看页面（输入框是否清空、是否出现停止按钮、是否已有新图）再决定，确认确实已发出就直接用该 `genId` 续跑第 2 段。
- **核对不通过想重抽**：任何新一轮生成或参考图上传都会向 Gemini 发送内容并额外消耗订阅额度，Agent 会先向你说明并取得明确确认，不会自行重抽。
- **审核拒图或额度用尽**：插件遵守 Google 自身的额度与内容审核规则。若 Gemini 页面提示额度耗尽或拒绝生成，调整提示词措辞或查看 Google 账号额度状态。
- **标签页收尾与保留结果页**：需要清理时（你确认看完、让 Agent 清理），Agent 只用 `tab_close({ tabId, browser })` 关闭本轮记录的那一个标签，**不整组关闭**。你**明确要求保留结果页**时，插件**不会**调用 `group_done` 或触碰任何标签组的保留状态——Agent 只会保持标签不动，并如实告诉你扩展对闲置约 30 分钟且未标记 `kept` 的标签组可能自动回收；如要长期保留，请自行把该标签拖出 MiniMax 标签组或手动重命名标签组。

## 网络访问与数据处理说明（隐私）

- **浏览器控制通道**：网页动作通过官方「浏览器扩展」（`mcode-browser`）插件的本机服务和 Chrome 扩展执行。Cookie、账号密码、登录态**不会被本插件脚本读取或写出**（Chrome 原有会话自行携带登录态）。
- **浏览器访问的网络目标**：仅访问 `https://gemini.google.com` 及该网页自身加载的 Google 静态资源/CDN 域名。
- **上传回执脱敏**：参考图上传被拒或结果未知时只返回固定原因码（如 `file_input_rejected`／`receipt_unconfirmed`），不把页面 URL、标题或工具原始文本带回模型。
- **本地脚本**：`cover_tools.py` 只用 Python 标准库和 Pillow 处理本地文件，**完全不发起网络请求**。
- **图片传输路径**：图片通过页面内 `<canvas>` 转为 base64 读回到本机内存，再落盘到你指定的本地目录；**不调用页面下载按钮，不经过第三方图床或中转服务器**。
- **视觉核对的数据去向（重要）**：用模型核对图片文字时，图片一定会从本地文件进入模型环节——如果当前对话模型本身支持看图，Agent 用 `read` 直接读取本地图片核对，**图片会作为多模态输入随模型请求发送给你当前使用的模型服务提供方**，但不会再额外上传到临时图床。如果模型不支持直接看图，技能指引**默认不上传：必须先向你说明并取得你的明确同意**，之后才会先加载 `mcode-tools-master` 技能，再调用 `mcode-tools upload_temp_url`（把图片上传到 MiniMax Matrix 临时空间换取临时 URL）和 `describe_images` 连接器核对——**这条路径会把图片上传到 MiniMax 临时存储并传给视觉理解服务**。如不希望图片外发，最稳妥的方式是由你本人直接在本地查看核对（并让 Agent 跳过图片读取与上传步骤）。
- 本插件**从不自己开标签**，只操作调用方明确提供/指定的浏览器标签页（`inputs.tabId` 必传，正整数）；缺失或非正整数时返回 `tab_required` 且不调用任何浏览器、bash 工具也不写文件；不以 Gemini 网址猜测并接管任何标签组里其它任务的标签；不调用 `group_status`／`tab_open`／`group_done`，也不触碰任何标签组的保留状态；不改你的 Gemini 设置、不清理 Cookie。收尾默认只关本轮 `tabId`；你明确要求保留结果页时只保持标签不动并如实说明闲置回收风险。

## License

Apache-2.0
