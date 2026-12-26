# Gemini 网页版生图（MiniMax Code 插件）

通过本机 Google Chrome 已登录的 Gemini 网页图片工作台（`gemini.google.com/image`，Nano Banana 3）生成公众号封面、海报与信息图。**消耗 Google 订阅额度，不调用付费 Gemini API，不需要 API Key。**

## 解决什么问题

写技术文章时封面常有中文标题、多组套餐名和具体数字，普通文生图容易写错字。本插件把「手动在 Gemini 网页版生图 → 取回高清原图 → 裁成公众号 2.35:1 → 核对文字 → 写进文章」的流程固化为**三段 `run_code` 脚本模板**，把原本二十多次模型工具往返压缩到 3 次脚本调用。

## 直接复制示例

- 「用 Gemini 给这篇公众号文章生成封面：主标题『周额度实测』，副标题『3 家 AI 编程订阅对比』，四张卡片分别是 MPlan Build 18.5 亿、M4 4.5–5 亿、OpenCode Go 53 亿（高亮）、Kimi 1.55 亿，插入到 article.md 开头」
- 「用 Gemini 画一张深色科技风的信息图，说明缓存命中、多账号归因、闲时半价三个坑」
- 「保持上一张封面其它不变，只把第 3 张卡片的数字 53 亿改成 37 亿」

**预期结果**：在 `images/` 下得到 `cover.png`（Gemini 原图，通常 1344×756）、`cover.jpg`（居中裁成 2.35:1，约 2400×1021，供公众号注入）与 `cover_900x383.jpg`（900×383）；核对文字无误后按规则插入 `article.md`。普通插图可只输出原图（`mode: "raw"`）。

## 前置条件

- **平台**：macOS 上的 MiniMax Code **桌面端本地会话**（不支持云端沙箱/纯 CLI 无桌面会话）。
- **浏览器**：用户自己的 Google Chrome 已登录 `https://gemini.google.com`（免费账号或 Google AI Plus/Pro 订阅均可，生图额度按 Google 官方规则计算），并已连接 MiniMax Code 的浏览器扩展 `mcode-browser`。
- **本地解释器**：`python3` 带 Pillow（仅用于本地图片解码与裁剪；无需安装任何 npm 包）。

## 安装与启用

- **方式一 · 从 Git 仓库导入**：MiniMax Code 插件市场 →「创建」→「从 Git 仓库导入」→ 粘贴 `https://github.com/yujuntea/mcode-gemini-image-plugin`（插件包就在仓库根目录）。
- **方式二 · 本地目录安装**：将整个插件目录复制为 `~/.minimax/plugins/gemini/`，MiniMax Code 会自动扫描识别并默认启用（来源显示「个人 / 本地」）。

## 工作原理

`skills/gemini-image/SKILL.md` 内含完整的三段脚本模板，Agent 依次执行：

1. **提交**：在插件专属标签组打开 `/image` 工作台 → 输入提示词 → 选 `16:9` 并点「发送」，记录已有图片基线后立即返回。
2. **等图（幂等可续等）**：每次在页面内轮询不超过 18 秒再返回，循环至拿到新图并转成 PNG dataURL；排队慢时可原样重跑本段续等，**不会重复发提示词**。
3. **取图与裁剪**：分片把 base64 数据取回本机，调用包内 `scripts/cover_tools.py` 解码并按 2.35:1 居中裁剪落盘。

## 网络访问与数据处理说明（隐私）

- **浏览器访问的网络目标**：仅访问 `https://gemini.google.com` 及该网页自身加载的 Google 静态资源/CDN 域名（Chrome 原有会话自动携带用户自己的 Cookie）。Cookie、账号密码、登录态**不会被脚本读取或写出**。
- **本地脚本**：`cover_tools.py` 只用 Python 标准库和 Pillow 处理本地文件，**完全不发起网络请求**。
- **图片传输路径**：图片通过页面内 `<canvas>` 转为 base64 读回到本机内存，再落盘到本机指定目录；**不调用页面下载按钮，不经过第三方图床或中转服务器**。
- **视觉核对的数据去向**：如果当前对话模型本身支持看图，直接本地读取核对，无需外传。如果模型不支持直接看图，技能指引会调用 MCode 内置的 `mcode-tools upload_temp_url`（把待核对封面图上传到 MiniMax Matrix 临时空间生成临时 URL）和 `describe_images` 连接器做文字核对——这一步会把封面图片传给 MiniMax 服务；如不希望图片外传，可由人工查看核对。
- 本插件只操作自己创建/复用的浏览器标签组，不改用户的 Gemini 设置、不清理 Cookie，完成后按需关闭自己的标签组。

## License

Apache-2.0
