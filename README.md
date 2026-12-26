中文 | [English](README.en.md)

# Gemini 网页版生图（MiniMax Code 插件）

通过本机 Google Chrome 已登录的 Gemini 网页图片工作台（`gemini.google.com/image`，Nano Banana 3）生成公众号封面、海报与信息图。**消耗 Google 账号的 Gemini 生图额度，不调用付费 Gemini API，不需要 API Key。**

> 非 Google 官方出品的社区插件。Gemini 为 Google 商标，使用时请遵守 Google 的服务条款与账号额度规则。

## 解决什么问题

写技术文章时封面常有中文标题、多组套餐名和具体数字，普通文生图容易写错字。本插件把「在 Gemini 网页版生图 → 取回高清原图 → 居中裁成公众号 2.35:1 → 视觉核对文字 → 局部改错/写进文章」固化为**三段 `run_code` 脚本模板**（另附一段可直接复制的局部改图脚本）。主生图链路只需 3 次脚本调用（另含文字核对与收尾），不用二十多次手动工具往返。

## 直接复制示例

- 「用 Gemini 给这篇公众号文章生成封面：主标题『周额度实测』，副标题『3 家 AI 编程订阅对比』，四张卡片分别是 MPlan Build 18.5 亿、M4 4.5–5 亿、OpenCode Go 53 亿（高亮）、Kimi 1.55 亿，插入到 article.md 开头」
- 「用 Gemini 画一张深色科技风的信息图，说明缓存命中、多账号归因、闲时半价三个坑」
- 紧接刚生成封面的同一对话发：「保持上一张封面其它不变，只把第 3 张卡片的数字 53 亿改成 37 亿」
- 改本地已有图片文件时给出绝对路径（Agent 会复用当前 Gemini 标签页或用 `tab_open` 打开 `/image` 工作台；改图脚本沿用页面当前比例，需要特定比例就在指令里写明）：「用 Gemini 把 `/path/to/cover.jpg` 里右下角的数字改成 37，其它版式不变，输出 16:9 图片」

**预期产物**（`prefix` 默认为 `"cover"`，传自定义 `prefix` 可改变文件名前缀）：

| 模式 | 在 `outDir` 下生成的文件 | 说明 |
|---|---|---|
| `wechat`（默认，公众号封面） | `cover.png`、`cover.jpg`、`cover_900x383.jpg` | `cover.png` 是 Gemini 无损原图（实测通常 1344×756）；`cover.jpg` 居中裁成 2.35:1、宽 2400（通常 2400×1021），供公众号封面注入；`cover_900x383.jpg` 为 900×383。 |
| `raw`（普通配图/海报） | 仅 `cover.png` | 原图落盘，不裁 2.35:1。 |

生成后 Agent 会先按技能要求核对封面文字与裁切，再决定写入文章或继续改图。

## 前置条件

- **平台与系统**：macOS 上的 MiniMax Code **桌面端本地会话**。脚本依赖本机浏览器扩展、`bash` 与 `/tmp` 临时路径，不支持云端沙箱、纯 CLI 无桌面会话或 Windows 原生环境。
- **浏览器与账号**：你自己的 Google Chrome 已登录 `https://gemini.google.com`（免费 Google 账号或 Google AI Plus/Pro 订阅均可，具体生图额度以 Google 官方规则为准），并已安装连接 MiniMax Code 的浏览器扩展 `mcode-browser`。首次使用建议先在 Chrome 里手动确认 `https://gemini.google.com/image` 能正常打开并生图。
- **Gemini 界面语言**：**建议中文界面**。脚本主选择器按中文按钮文案适配；非中文界面可能退化到提示你手动补点发送（返回 `submitted: false` 或 `pending`）。
- **Python 3 与 Pillow**：仅用于本地图片解码与裁剪，无需安装任何 npm 包。请确认 Agent 可调用的 `python3` 带 Pillow：

  ```bash
  python3 -c "import sys, PIL; print(sys.executable, PIL.__version__)"
  # 若报 ModuleNotFoundError，用同一个 python3 安装：
  python3 -m pip install Pillow
  ```

  若 pip 报 `externally-managed-environment`（如 Homebrew Python 受 PEP 668 保护），建议用 `python3 -m venv /tmp/cover-venv && /tmp/cover-venv/bin/python3 -m pip install Pillow` 建虚拟环境安装，并把 `/tmp/cover-venv/bin/python3` 这个解释器路径告诉 Agent（或改用 python.org 官方安装版）。

  注意：macOS 常有多个 `python3`（如 `/usr/bin/python3` 与 Homebrew/官网安装版）。如果你在终端里能 import Pillow、插件里却报缺模块，多半是 Agent 进程解析到了另一个 `python3`，告诉 Agent 用哪个解释器绝对路径即可。
- **公众号文章目录结构（仅写进文章时需要）**：若要把封面插入 `article.md`，图片目录请用该 `article.md` 同级下的 `images/`。只有当本机装有另一个独立的 `wechat-publish` 技能脚本 `transform.py` 且工作区是 `articles/<slug>/article.md` 结构时，插件才会顺带调用它做转换校验；**没装 `wechat-publish` 不影响封面图片生成**。

## 安装与启用

- **方式一 · 从 Git 仓库导入**：MiniMax Code 插件市场 →「创建」→「从 Git 仓库导入」→ 粘贴 `https://github.com/yujuntea/mcode-gemini-image-plugin`（插件包就在仓库根目录）。
- **方式二 · 本地目录安装**：克隆或下载本仓库后，把包含 `.minimax-plugin/plugin.json` 的整个目录复制为 `~/.minimax/plugins/gemini/`，确保入口文件位于 `~/.minimax/plugins/gemini/.minimax-plugin/plugin.json`（不要多套一层同名目录）。MiniMax Code 会自动扫描识别并默认启用（来源显示本地/个人）。若当前会话里还没出现 `gemini:gemini-image` 技能，新开一个会话或在插件管理面板确认 `gemini` 已启用即可。
- 在桌面客户端导入或本地安装后默认启用，无需额外设置；本插件依赖你本机的 Chrome 浏览器，只适用于桌面端本地会话，不支持云端会话，也不需要连接任何 App 或填写 API Key。

## 工作原理

`skills/gemini-image/SKILL.md` 内含可直接运行的脚本模板，由 Agent 通过 `run_code` 执行：

1. **提交**：在本插件专属标签组打开 `/image` 工作台 → 输入提示词 → 在页面脚本里先保存已有图片基线、再选 `16:9` 并点「发送」→ 立即返回（约 10–20 秒）。
2. **等图（幂等可续等）**：每次在页面内短轮询（单次 `evaluate` 不超过 18 秒，远低于约 90 秒的工具超时），拿到新图后用 `<canvas>` 转为 PNG dataURL。排队慢时原样重跑本段续等，**不会重复发送提示词、不会重复消耗生图额度**。
3. **取图、解码与裁剪**：按约 5.8 万字符分片把 base64 读回本机，写入临时文件后调用包内 `skills/gemini-image/scripts/cover_tools.py` 解码并按 2.35:1 居中裁剪落盘，临时文件自动清理。
4. **局部改图**（改错字、改数字/配色）：在目标标签页跑专用的「改图准备与提交」脚本挂载参考图并发出改图指令，随后接第 2、3 段取图落盘（用返回的 `genId` 校验防止拿错图）。想保留上一版可改 `prefix` 或先备份旧文件。

内置护栏：提示词已发出但比例没选上会明确报 `ratioOk: false` 并禁止盲目重发；快照兜底点击会跳过处于禁用态的发送按钮；页面刷新导致基线丢失或 `genId` 不属于本轮生成时显式报错，不会拿旧图冒充。

## 常见问题与排查

- **排队久 / 返回 `pending: true`**：Gemini 高峰排队可能超过 4 分钟。第 2 段单次最多等约 280 秒，没等到会返回 `pending: true`，Agent 原样重跑第 2 段即可续等；不要因为慢就手动重跑第 1 段。
- **封面数字或中文写错**：优先在**同一个对话**里发局部改图指令（如「只把第 3 张卡片的 X 改成 Y，其它完全不变」），比整张重抽稳定。
- **报 `baseline __geminiBaseSrcs missing` 或 `genId mismatch`**：多半是生成途中页面被刷新/跳转，或标签页被别的任务复用。让 Agent 按页面实际状态重新走流程即可，不会拿页面旧图充数。
- **审核拒图或额度用尽**：插件遵守 Google 自身的额度与内容审核规则。若 Gemini 页面提示额度耗尽或拒绝生成，调整提示词措辞或查看 Google 账号额度状态。
- **标签页收尾**：完成后默认只关闭本插件自己的标签组（`group_done`），不动你其它 Chrome 标签。想在浏览器里继续手动操作，可让 Agent 保留标签组。

## 网络访问与数据处理说明（隐私）

- **浏览器访问的网络目标**：仅访问 `https://gemini.google.com` 及该网页自身加载的 Google 静态资源/CDN 域名（Chrome 原有会话自动携带用户自己的 Cookie）。Cookie、账号密码、登录态**不会被脚本读取或写出**。
- **本地脚本**：`cover_tools.py` 只用 Python 标准库和 Pillow 处理本地文件，**完全不发起网络请求**。
- **图片传输路径**：图片通过页面内 `<canvas>` 转为 base64 读回到本机内存，再落盘到你指定的本地目录；**不调用页面下载按钮，不经过第三方图床或中转服务器**。
- **视觉核对的数据去向（重要）**：核对封面文字时图片一定会离开本地图片文件进入模型环节——如果当前对话模型本身支持看图，Agent 用 `read` 直接读取本地图片核对，**图片会作为多模态输入随模型请求发送给你当前使用的模型服务提供方**，但不会再额外上传到临时图床。如果模型不支持直接看图，技能指引会先加载 `mcode-tools-master` 技能，再调用 `mcode-tools upload_temp_url`（把封面图上传到 MiniMax Matrix 临时空间换取临时 URL）和 `describe_images` 连接器核对——**这条路径会把封面图片上传到 MiniMax 临时存储并传给视觉理解服务**。如不希望图片外发，最稳妥的方式是由你本人直接在本地查看核对（并让 Agent 跳过图片读取与上传步骤）。
- 本插件只操作自己创建/复用的浏览器标签组，不改你的 Gemini 设置、不清理 Cookie，完成后按你的需要关闭自己的标签组。

## License

Apache-2.0
