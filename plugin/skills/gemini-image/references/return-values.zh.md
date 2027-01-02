# gemini-image — 第 1 / 2 / 3 段与参考图改图返回说明（中文）

## 加载块级失败（三个阶段共用，结构化返回——绝不抛异常）

共享加载块在**任何 `tools.read` 之前**先严格解析 `inputs.skillLocation`：只接受绝对文件系统路径（POSIX `/…` 或 Windows 盘符 `C:\…`／`C:/…`，盘符大小写不敏感）或主机为空／为 `localhost` 的 `file://`／`files://` URI（例如 `file:///C:/…` 与 `file://localhost/C:/…` 解析为 `C:/…`）。**URI 形式**会拒绝 query/fragment、无法解码的百分号、解码后出现的 `..` 段（含 `%2e%2e`）、控制字符/NUL、单斜杠 `file:/` 形式以及非绝对结果；**绝对文件系统路径**只拒绝控制字符/NUL、非绝对路径（如相对路径）以及**字面** `..` 段——字面 `%2e%2e` 目录名、`?`、`#`、`%ZZ` 在文件系统路径中是合法文件名字符、不构成穿越，按字面处理且**不拒绝**（边界补充：前导 `//`（UNC 形式，如 `//server/share/…`）不被接受，仅接受单斜杠开头的 POSIX 绝对路径或 Windows 盘符；URI 形式的 query/fragment 检查在**百分号解码之前**执行，因此 `%3F`／`%23` 解码后是字面 `?`／`#` 字符，按字面处理并放行）。**信任模型**：认证来源是宿主加载的 SKILL.md 正文里内嵌的六个脚本 SHA-256；被执行字节必须与发布版逐字节一致，校验发生在 `DATA_DIR` 占位符替换前、任何代码执行前。`inputs.skillLocation` **只用于定位**，**不是认证来源**；同目录 `SKILL.md` 的 frontmatter `name: gemini-image` 检查（`__verifySkillHome`）**仅是一致性检查、不是认证来源**。随后用 `tools.read` 分页读取六个已安装脚本（`scripts/common.js`、`stage1.js`、`stage2.js`、`stage3.js`、`stage3_runner.py`、`cover_tools.py`），并在 `DATA_DIR` 占位符替换前、任何代码执行前逐个校验内嵌 SHA-256（CRLF 归一为 LF、UTF-8 字节）。加载块把解析后的技能目录作为新输入 `skillDir` 传给阶段脚本，加载块本身绝不调 bash。**不做根白名单**：绝不把技能目录与 `<activeDataDir>/plugins/`、`<activeDataDir>/skills/` 或 `<activeDataDir>/v2/plugin-cache/official/` 比对，也不因目录位置拒绝。在三阶段共用的 `common.js` 绑定解析处（`tab_required` 门之后），同一次 Python 探测还会用 `os.path.realpath` 解析 `inputs.skillDir` 是否为目录（探测内部使用规范化路径，不把它返回给调用方，也不出现在任何错误文案中）：无法解析或结果不是目录时以 `stage: "tool_binding"`、`code: "skill_dir_unresolved"` 的固定文案 fail-closed（零浏览器调用、零文件写入、零执行）；成功路径返回规范化后的目录，第 3 段用它覆盖 `inputs.runnerPath`。**已知局限：** SHA-256 绑定证明「执行的字节与发布版一致」，**不等同**于宿主可信安装位置＋规范化实际路径绑定（字节相同但位于可写目录的副本仍能通过）；realpath 规范化只消除绑定解析处的符号链接歧义，不认证位置。

- `validate`（加载块级，`code: "skill_location_invalid"`；STAGE 非法为 `code: "stage_invalid"`）：路径参数失败——零 `tools.read` 调用、零 bash 调用、零浏览器调用、零执行。改正 `inputs.skillLocation` 后重跑；不要用同一个值自动重试。
- `skill_dir_unresolved`（`stage: "tool_binding"`，由三阶段共用的绑定解析在 `tab_required` 门之后抛出）：加载块传入的 `inputs.skillDir` 无法用 `os.path.realpath` 解析或结果不是目录——固定文案（不回显路径）、零浏览器调用、零文件写入、零执行。核对 `inputs.skillLocation`／已安装技能目录后重跑。
- `load_failed`：`code` 取 `skill_name_mismatch`（SKILL.md 读不到或 frontmatter 的 `name` 不是 `gemini-image`）、`script_read_failed`（脚本读不到/缺失）、`script_incomplete`（分页读取被截断或结果未确认）、`script_integrity`（脚本 SHA-256 与内嵌发布值不符——绝不进入阶段 `AsyncFunction`）。零 bash 调用、零浏览器调用、零文件写入。
- 两类都带固定的零副作用字段 `promptWritten: false`、`referenceAttached: false`、`previewOk: null`、`baselineReady: false`、`pending: false`、`transient: false`、`terminal: true`、`needsHuman: true` 与固定 `error`——原始路径、URI 与工具文本绝不回显。它们不是 pending/transient：不得自动重试；修正输入或重装已发布插件。

## 第 1 段（提交与参考图改图）

**`validate`** 在任何浏览器调用之前返回（`inputs.skillLocation` 缺失/无效、`prompt` 缺失/非字符串、`aspectRatio` 不是 `宽:高` 格式、`browser` 不是 `"chrome"`／`"edge"`（仅省略／`null`／空串时缺省 `"chrome"`，布尔与数字等其它值均拒绝），或 `workbenchUrl` 不是 `https://gemini.google.com` 同域地址或含空白字符）：没有打开标签也没有发送，改正 `inputs` 后重跑即可。（加载块级的 `inputs.skillLocation` 失败见上面「加载块级失败」：`stage: "validate", code: "skill_location_invalid"`，零 `tools.read` 调用。）

**`await_send_confirm`** 同样在**任何浏览器调用之前**返回：没有开标签、没有往页面写提示词、也没有发送。未授权运行因此**不做任何页面检查**——无法得知工作台是否可达、提示框是否存在、目标宽高比是否可选；若需要在请求确认前确认这些，请用只读方式（例如请用户自行打开页面）确认，**绝不要为了预检而带 `inputs.sendConfirmed: true` 试跑**。把目标站点、提示词摘要与「将消耗一次生图额度」告诉用户，**用户明确确认后**再带 `inputs.sendConfirmed: true` 当作一次普通首跑重跑本段（被拦下的那一轮什么都没留下，没有可续跑的 `tabId`）。

**`tab_required`** 在 `inputs.tabId` 缺失或不是正整数时返回：本插件从不自己开标签，从不调用 `group_status`／`tab_open`、不会新建或复用标签、也绝不触碰任何标签组的保留状态。该返回发生在**纯参数校验之后（`sendConfirmed` 门之后）、解析浏览器绑定之前**——零 bash 调用、零浏览器调用、零文件写入、不做参考图校验也不创建快照。固定文案要求调用方自己打开 Gemini 工作台标签（例如用宿主自己的浏览器工具）并把该标签 id 作为 `inputs.tabId` 传入；没有打开、导航、写入或发送任何东西。请先自行开标签，再用该正整数 `inputs.tabId` 重跑。

**`reuse_goto`／`origin`** 不要盲目重跑：显式 `tabId` 的普通生成会在草稿检查后 `goto` 工作台，`reuse_goto` 表示该次导航失败；`origin` 只回 `location.origin`，绝不回完整网址，因此查询参数与片段不会泄露回模型。**`goto` 之前**的草稿检查现在对任何非 Gemini 且非 `about:blank` 的标签直接返回 `stage: "origin"`（**零导航、零写页**；请调用方自行把标签打开到 Gemini 工作台后重跑），而 `about:blank` 被明确识别并允许正常导航。

**`inputs.tabId` 必传，且是调用方授权标签**：正整数 `tabId` 直接使用。普通生成先做未发送草稿检查（`editor_missing`／`composer_check`／`tab_busy`／`composer_not_empty`）再 `goto` 工作台；参考图改图**绝不 `goto`**、留在当前 Gemini 对话，只做来源／忙碌检查后 unhide、上传、验证、写入、发送。宿主侧标签权限报错按终止回执（`terminal`）处理。本插件从不调用 `group_status`／`tab_open`，也不触碰任何标签组的保留状态。

**`composer_check`** / **`composer_not_empty`** 在复用显式标签、任何导航/写入/上传之前返回：前者表示无法核验该标签是否留有未发送草稿（包括找不到同时包含提示框与图片上传控件的输入区），后者表示提示框或输入区已有未发送文字或任何待发送附件（任意 `input[type=file]` 已选中的文件（如 PDF）、任意大小的图片、输入区内的文件卡片元素）——此时没有导航、写入、上传或发送，请先让用户清空或保留该内容。

**`attachment_set`** 表示已确认的参考图预览旁又出现了未获准的附件（新增图片、文件控件里的文件或文件卡片，不限于大图预览；附件按上传前基线做差分，**预览同容器内独立的纯文本文件卡片同样算附件**，停发且此时 `referenceAttached: true`、`extraAttachments >= 1`）；普通（非参考图）生图则表示写入前或发送点击前发现任何未授权附件（普通生图不携带任何附件；找不到输入区时返回 `composer_check`）：未写入、未发送、未点击发送按钮。参考图模式的该校验现在也提前到**写入提示词的表达式内、任何编辑动作之前**：预览已被替换/消失（`previewOk: false`）或已有额外附件时停在 `attachment_set`，带 `promptWritten: false`、`referenceAttached: true`、`previewOk` 与 `extraAttachments`——编辑器未被触碰（发送前复查仍按既有 `baselineReady: true`）。

**`ref_path`** 表示参考图未通过上传前校验：Python 先 `os.lstat` 拒绝末级符号链接与 Windows 重解析点，再以**单个文件描述符**（`O_RDONLY | O_NOFOLLOW | O_BINARY | O_NONBLOCK`，不跟随末级符号链接、命名管道不阻塞）打开解析后的路径；打开后 `fstat` **先判类型**（非普通文件→`not_regular`，不读入），并用 `os.path.samestat` 与 `lstat` 核对身份（不一致→`symlink`），再校验不超过 **50 MiB** 并从同一个 fd 读取一次并用 Pillow 校验，最后把已校验字节写入本轮新建的 0700 私有目录中的 0600 独占快照；上传与回执核对**只使用该快照路径**（绝不再按原路径重读）；快照目录保留到预览与提交确认结束，由统一的 `finish()` 在所有出口清理，清理失败时返回 `snapshotCleanupFailed: true` 与固定文案 `snapshotCleanupError`（绝不回显原始工具文本）。路径由 Python 按平台原生路径规则校验（Windows UNC 路径合法；JavaScript 只原样传递字符串，不 trim）。`reason` 取值：`not_absolute`（相对路径）、`bad_path`（路径或 realpath 含换行符）、`symlink`（末级为符号链接／重解析点，或 lstat/fstat 身份不一致）、`missing`（不存在或不可读）、`not_regular`（非普通文件，如命名管道）、**`too_large`（超过 50 MiB 上限）**、`no_pillow`（`python3` 与 `python` 均未导入 Pillow，请先按 README 的 `-I` 虚拟环境说明安装 Pillow 后重试）、`invalid_image`（Pillow 校验失败）、`snapshot_failed`（私有快照创建失败）、`receipt_unconfirmed`（缺少退出码）、`background_pending`（校验命令仍在后台运行，快照清理状态未知——返回体会原值透传宿主 `taskId`（缺失时为 `null`），固定文案说明后台仍在运行、快照清理状态未知、**do NOT re-run**、nothing was uploaded/written or sent；等该后台任务结束后再人工核对，不要直接重跑）：以上均为未上传、未写入、未发送。

**`upload_area`** 表示图片上传控件不在「同时包含提示输入框、显式输入区语义且不含模型回复」的输入区容器内（绝不接受 body/html/整页根）：参考图未上传、也未发送。

**`editor_missing`** 表示没找到 Gemini 提示输入框（中英文 `为 Gemini 输入提示` / `Enter a prompt for Gemini`）、脚本拒绝写入任意文本框。两种变体：显式标签的草稿检查先于任何 `goto` 返回该状态，因此没有导航、写入或发送；写入表达式在标签已被 `goto` 到工作台之后返回该状态——没有写入、也没有发送（以 `promptWritten: false` 为准，页面可能仍在加载），核实页面后稍后重跑即可。

**`unhide`／`pre_attach_check`／`attach`** 表示目标标签当前不在 `https://gemini.google.com`、挂载前来源或带本轮唯一标记的文件控件丢失，或 `attach_files` 明确拒绝上传（例如 ref 错误、路径非法、本地文件不存在、上传控件被禁用，或官方失效引用报错 `Ref <ref> is stale or unknown (the page changed). Call snapshot again.`——映射为 `reason: "file_input_rejected"`，绝不当作 `attach_unknown`）：**参考图未上传、提示词未发送**（`referenceAttached: false`）。只有官方回执首行 `Attached 1 file(s) to <ref>:` 的 ref 等于本轮 `fileRef`、`- <路径>` 行精确等于本轮实际上传的私有快照路径、且状态/警告行不含 `unconfirmed`/跳转提示才算已挂载（文件名或数据行里出现 `unconfirmed`、`not found` 等字样不算协议状态）。

**`attach_unknown`** 表示上传结果**未知**（超时、断连、提交期间跳转、取消、阻塞或回执缺失/未确认）：此时 `referenceAttached: false`，脚本停在写提示词与发送之前，必须先 `snapshot` 核实参考图是否已挂上——绝不能对用户说「参考图未上传」，绝不盲目重跑；确认挂载之后的所有结果都带 `referenceAttached: true`——文件**已挂载**，绝不能对用户说「参考图未上传」、绝不盲目重跑（再跑一次会再挂一张图并重复扣费）。`attach_files` 抛异常归为 `attach_unknown`（`reason: "tool_threw"`）。

**`upload_restore`** 表示上传控件的临时 DOM 恢复失败——**任何非成功恢复结果**都会在预览/写入/发送之前停手：`referenceAttached` 保持 `true`（附件回执已确认）、`domRestoreFailed: true` 与固定 `domRestoreError` 保留，恢复句柄留在页面里，需先核实并恢复页面再行动；绝不因恢复失败重复上传或发送。恢复句柄只在本轮记录 token 与元素属性都等于本轮 `UP_TOKEN` 时才被认领，异轮句柄以页面 code `foreign_handle` fail closed（保留句柄、零 DOM 改动），并映射为本 `upload_restore` 阶段。`attach` 终止路径同样置 `uploadDomRestoreFailed`；`unhide` 收到终止回执时也会置 `domRestoreFailed` 标志（`domRestoreFailed: true`）且不再发任何页面调用（终止回执后零页面操作）。

**`upload_restore_pending`** 表示 `unhide` 因页面已有未释放的 `window.__tmpUploadEls` 句柄或带 `data-gemini-upload-token` 的异轮元素而拒绝改动 DOM（页面 code `restore_pending`）：返回 `ok: false, stage: "upload_restore_pending", domRestoreFailed: true` 与固定 `domRestoreError`，`referenceAttached: false`、`previewOk: false`，零 DOM 改动、零上传/写入/发送。先 `snapshot` 并恢复页面再行动，绝不盲目重传。

**`pre_attach_check`** 且 `reason: "snapshot_changed"`（原因码 **`snapshot_changed`**）表示 `attach_files` 前对私有快照的复核失败（不再是普通非符号链接文件，或 size／SHA-256 变化）：未上传、不重传——核实参考文件后用新一轮重试。

**`preview_area`** 表示无法确认输入区归属：公共祖先必须是显式输入区容器（`form`、composer、input-area 或 `text-input-field`），绝不接受 `body`／`html`／整页根，也不得包含模型回复——上传控件在输入区外时停在这里，而不是把整页延迟加载图当成预览，此时参考图已挂载但未写入未发送，先 `snapshot` 再决定。

**`thumb`** 表示 15 秒内没出现新的参考图预览——只有**位于该显式输入区内**、**位于所有模型回复容器之外**、至少 100px 的新 `blob:` 图片元素才算数，历史回复或历史用户消息里延迟加载的图都不算；此时未写入也未发送，先 `snapshot` 核对文件格式再决定；预览等待期间浏览器调用直接抛异常时同样返回固定的 `thumb`（`referenceAttached: true`，不回显原始异常）。

**`preview_lost`** 表示发送前参考图预览已不在该输入区内：提示词**未发送**、未点击任何按钮——先核实页面以及参考图是否仍在，再决定是否重跑。

**`origin_after_attach`** 表示参考图挂载**之后**、写提示词/准备/点击发送之前标签离开了 `https://gemini.google.com`：文件已在页面里、远端上传状态未知、提示词**未发送**——先核实页面（以及标签是否已回到空白输入框的 Gemini 页）再决定是否重跑。它与 `origin` 一样只回 `location.origin`。

**`prepare_unknown`** 表示准备表达式失败或结果无法解析：未发送，且第 2 段基线可能没存上（`baselineReady: false`）。

**`genid`** 表示发送或准备点击前页面生成标识已不是本轮 `genId`：另一轮可能已接管该页，本轮未点击任何发送——先核实标签归属，不要用返回的 `genId` 继续。

**直接发送结果（唯一的发送路径是页面表达式内的直接点击；没有任何替代发送路径）**：

- `snd.sent === true`：进入有界（8 秒）提交确认——输入框清空、进入生成状态、或新回复里出现新图即视为已提交。`ok` 只在 `submitted && ratioOk` 时为 `true`，成功返回 `submitted`／`ratioOk`／`baselineReady: true`／`promptReady`／`genId`／`tabId`／`reusedExplicitTab`／`browser`／`ms`。
- 页面表达式运行但**没有点击**（`sent: false`）：不会点击任何发送按钮，返回明确阶段之一：`send_button_missing`（没有唯一允许的发送按钮／已禁用／不可点击）、`tab_busy`（点击前可见停止按钮／已在生成）、`type`（提示词读回不一致）、`send_ambiguous`（匹配到多个发送按钮）、`preview_lost`、`attachment_set`、`composer_check`（找不到输入区）、`genid`、`origin`。此时提示词仍在输入框、`baselineReady: true`——先看页面，再决定手动发送或核实无提交后重跑；**不要盲目重跑第 1 段**。
- 发送回执丢失／抛错／不完整：返回 **`send_unknown`**，`submitState: "unknown"`、`baselineReady: true`、保留 `genId` 与发送前基线；**点击是否生效未知**，不会再点第二次，也**不得声称未扣额度**——先核实页面（输入框是否清空、是否出现停止按钮、是否已有新图）；若确实已发出，用该 `genId` 续跑第 2 段。
- 发送或提交确认期间收到终止回执（含行首 `JS_DIALOG` 协议前缀）：返回 `terminal: true`、**`stage: "terminal"`**、`code`（`dialog` 等）、`needsHuman`、`submitState: "unknown"`、`baselineReady: true`、`genId`——**点击是否生效未知**，不再执行任何页面操作，绝不盲目重发。

**`send_ambiguous`** 表示在已确认的输入区（或其表单）内匹配到多个发送按钮：未点击——先 `snapshot` 核实哪个控件是发送按钮。

**`tab_busy`（写入前／上传前）** 表示普通模式草稿检查（`goto` 之前）或参考图上传前检查发现可见停止按钮：没有导航／上传／写入／发送，**不返回 `genId`**，页面的 `genId`、基线与缓存图保持不动——等那一轮结束并用它自己的 `tabId`／`genId` 续跑第 2 段，或稍后重试。

**`tab_busy`（发送前）** 表示停止按钮出现在提示词已写入输入框之后、发送点击之前：`promptWritten: true`、`referenceAttached` 如实反映附件状态、提示词仍在输入框，未发送也未点击任何按钮。若发生在保存本轮基线之前的准备阶段忙碌检查，返回 `baselineReady: false` 且没有本轮 `genId`（页面原有 `genId`／基线未动）；若发生在点击前的复查，则是 `sent: false` 形态，返回 `baselineReady: true` 并带本轮 `genId`。**两种情况下都不得直接续跑第 2 段**（什么都没发出，基线/会话可能属于另一轮）：先 `snapshot` 核实页面，只有确认旧基线未被替换后才可用旧 `genId` 续等，否则在确认未提交后手动发送，或重新取得明确确认后开新一轮。恢复方式始终以 `promptWritten`／`referenceAttached`／`baselineReady`／`genId` 判断，绝不只看 stage 名称。

**`terminal`** 表示浏览器工具调用被拒、用户拒绝、工具明确禁止重试，或回执带行首 `JS_DIALOG` 协议前缀（`code: "dialog"`, `needsHuman: true`）：收到该回执后未再执行任何后续页面操作、写入提示词或补存基线（`promptWritten` 等状态字段如实反映此前结果，写入期间收到的终止回执使 `promptWritten: null`）；原始工具文本从不回显（只回固定文案）。

**`type`** 表示页面内写入后读回不一致、或发送前复查发现内容被改动，**发送按钮未被点击**——该分支只可能出现在本轮已带 `inputs.sendConfirmed: true` 的运行里，即本次生成已获授权：写入阶段的 `type` 返回 **`baselineReady: false`（类型失败绝不保存基线）**、`promptWritten: true`（写调用抛错或回执无法解析时为 `null`）：**手动发送后无法用脚本自动取图（第 2 段没有已保存基线会直接失败），只能人工处理或重新发起一轮（需重新确认）**；发送前复查的 `type`（见上条 `sent: false`）返回 `baselineReady: true`、`promptWritten: true`：先 `snapshot` 核实页面，手动补输正确提示词并发送后，可用本轮 `genId` 继续第 2 段；**任何进一步的新一轮生成仍需重新取得明确确认。**

**`promptWritten` 三态（每个返回分支都带）**：`false` = 未写入或已知的写入前拒绝（`editor_missing`／`composer_not_empty`／`origin`／`attachment_set`／`area_missing`）；`true` = 写入已执行（包含读回不一致的 `type`）；`null` = 写入调用抛错、回执无法解析或写入回执被判为终止回执（例如成功回执带行首 `JS_DIALOG`），**是否已写入未知**。`referenceAttached` 与 `previewOk` 同样随每个分支返回（非改图模式 `previewOk` 为 `null`）。

**比例按钮**：`ratioOk` 以页面回读为准——只点比例菜单内未禁用选项（disabled／aria-disabled 已排除）并在点击后回读菜单选中状态或比例按钮当前值确认一致才置 true；比例按钮的 `aria-label`／`innerText`／`textContent` 字段归一化后**分别匹配**（重复字段先去重、两侧边界检查），因此按钮文案重复出现同一个比例不会造成误判失败，选错比例仍为 `ratioOk: false`；点击未生效保持 `ratioOk: false`（提示词仍已发出）。

**标签组与 `tabId`**：本插件从不调用 `group_status`／`tab_open`、不新建或复用标签、也不触碰任何标签组的保留状态；`inputs.tabId` 必传（正整数）。获取方式：调用方用宿主自己的浏览器工具打开 Gemini 工作台标签，把该标签 id 传入。

**副作用判定**：仅凭 `stage` 名称不能断定零页面副作用。`validate`、`await_send_confirm`、`tab_required` 与在任何浏览器调用前返回的绑定失败（`tool_binding`）确实零页面副作用——`tab_required` 同时零 bash 调用、零文件写入，第 2／3 段的 `tool_binding` 也在任何页面调用前返回；其余失败必须结合 `referenceAttached`（参考图是否已进入页面）、`previewOk`（预览是否已确认）、`promptWritten`（提示词是否已写入输入框，`null` 表示未知）与返回的 `tabId` 判断——只要其中任一项表明已经导航／写入，或 `attachment_set` 是在写入之后才发现的，重试前都要先检查页面。**在 `send_unknown` 或发送/验证期间的 `terminal`（`submitState: "unknown"`）之后，确认页面上是哪一次生成之前，不要用返回的 `genId`／`baselineReady` 续跑第 2 段或第 3 段。**

## 参考图改图模式额外返回

参考图改图模式（传了 `refImagePath`）与普通模式共用同一套返回：

- `validate`：`inputs.skillLocation`、`refImagePath`、`prompt`、`browser` 缺失或非法（未触碰任何页面，补齐后重跑）；`inputs.tabId` 缺失或非正整数时返回 `tab_required`（零 bash 调用、零浏览器调用、零文件写入）。
- `await_send_confirm`：**参考图未上传、提示词未发送**：把参考图路径、提示词摘要与额度消耗告诉用户，用户明确确认后再用 `inputs.sendConfirmed: true` 重跑。
- `origin`／`unhide`／`pre_attach_check`／明确拒绝的 `attach`：**参考图未上传、提示词未发送**（`referenceAttached: false`）：不要盲目重跑，先确认该 `tabId` 是否仍是用户指定的工作台。
- `attach_unknown`／`preview_area`／`thumb`／`preview_lost`／`origin_after_attach`／`upload_restore`／`upload_restore_pending`／`attachment_set`／`upload_area`／`ref_path`／`editor_missing`／`type`／`prepare_unknown`／`genid`／`send_button_missing`／`send_ambiguous`／`tab_busy`／`send_unknown`／`terminal` 的含义见上文各条；`pre_attach_check` 的 `reason: "snapshot_changed"` 亦见上文。
- `type`（写入阶段）参考图已挂但提示词读回不一致，脚本已拦截、**发送按钮未点击**、`baselineReady: false`、`promptWritten: true`：**手动发送后无法用脚本自动取图（第 2 段没有已保存基线会直接失败），只能人工处理或重新发起一轮（需重新确认）**。（若为发送前复查的 `type`，见上条 `sent: false`：`baselineReady: true`，可手动发送后用本轮 `genId` 续跑第 2 段。）
- `send_unknown`（`referenceAttached: true`，`submitState: "unknown"`）与发送/验证期间的 `terminal`（`submitState: "unknown"`）：点击是否生效未知，发送前基线与 `genId` 已保留、没有再点第二次、也不得声称未扣额度，先核实页面；状态未知期间绝不重跑第 1 段。
- 任何情况下都不要盲目重跑本轮第 1 段（改图模式）以免重复挂图或重复扣费。

## 第 2 段（等图）返回

- `validate`：缺少 `tabId`／`genId` 或 `browser` 非法，在任何浏览器调用之前返回。
- `maxWaitMs`（可选输入）：以毫秒覆盖外层等待预算的正有限数字；超过 280000 会封顶为 280000，非数字／非有限／非正值回退默认 280000。
- `tool_binding`：绑定缺失/不唯一/缺 `evaluate`/未通过官方注册表核验，在任何页面调用之前返回。
- 成功：`ok: true`，带 `w`／`h`／`len`／`genId`／`attribution`（`generated-alt` 或 `response-container`）／`waitedMs`／`tabId`／`browser`／`toolPrefix`。
- `pending: true`（可续等）：`code: "timeout"`；`attribution` 为 `unverified`（已出现新回复根或新图）或 `none`（两者都没有）；`stillRunning` 表示页面是否仍在生成。可恢复的短暂工具错误返回 `pending: true, transient: true`，间隔几秒重跑，连续 3 次先 `snapshot`。每次 `evaluate` 的上限取 `min(18 秒, 外层剩余预算)`；剩余不足 1 秒时不再发 `evaluate`，直接返回这个可续等的 `pending: true, code: "timeout"` 结果。异步解码同样受预算约束（`Promise.race`）：解码超时或 reject 都不写画布，继续等待或返回该 pending timeout 结果。
- 解码**前后各执行一次完整候选筛选**：同一唯一新回复根、同一 `img` 对象、`src` 未变、仍连接、仍是该根候选池**最后一张**合格图、`complete === true` 且自然宽高均 > 0；稍后追加的新合格图会成为最终保存的那张。会话键（`window.__geminiSessionKey` = `location.pathname`，第 1 段提交确认后写到 `window`、绝不回传）在每次轮询开始与写画布前比对：缺失 → `stage: "baseline"`；只允许一次正常的「工作台→会话」跳转（`/image` 或 `/` → `/app/…` 或 `/gem/…`）并钉住；其余任何路径变化（含会话间切换、跳回工作台、连续两次跳转）都是致命 `stage: "attribution_unverified", code: "conversation_switched"`。
- `attribution_unverified`（致命终止，`ok: false, pending: false, terminal: true`）：`code: "ambiguous_replies"` 表示点击前基线之后新增了**多于 1 个**稳定回复根（包括还没出图的回复根）；`code: "unconfirmed_reply"` 表示 `window.__geminiPreClickStable` 缺失或候选图无法归属到唯一的新回复根；`code: "conversation_switched"` 表示记录的会话路径发生变化（除唯一允许的「工作台→会话」跳转外）——都带 `attribution: "unverified"`、`needsHuman: true`，绝不猜；`conversation_switched` 不写画布、不自动视觉核对，只回固定文案（不回显 URL／路径）。
- `baseline`：`window.__geminiBaseSrcs` 缺失（页面刷新/跳转）或会话键 `window.__geminiSessionKey` 缺失——停止等待并 `snapshot`；只要提示词可能已经发出，绝不要重跑第 1 段。
- `origin`（只带 `location.origin`）／`genid_mismatch`（页面生成标识不是本轮 `genId`，含 `expectedGenId`／`actualGenId`）——停止并检查标签页，不读取任何图。
- 终止类工具错误（`pending: false, terminal: true`）：`stage` 为 `tab_missing`（标签已关闭）／`needs_human`（需人工接管，含 `JS_DIALOG` 对应 `code: "dialog"`、`needsHuman: true`，不回显对话框文本）／`retry_refused`／`terminal`，均带 `code`、`needsHuman` 与固定 `error`——立即停止等待并按该状态处理，不要重跑第 2 段。

## 第 3 段（取图落盘）返回

- `validate`：`tabId`／`outDir`／`genId`／`prefix`／`browser` 非法，或 `runnerPath` 不是加载块派生出的绝对路径 `.../scripts/stage3_runner.py`（`inputs.runnerPath must be the absolute path of scripts/stage3_runner.py derived by the Stage 3 loader from the verified skill directory (relative paths and other scripts are refused)`）。`inputs.runnerPath` 由 `STAGE = 3` 的加载块用已核验技能目录强制覆盖，调用方传入的值会被忽略。
- `tool_binding`：在任何页面调用之前返回。
- `interpreter_probe`：解释器探测被工具层拒绝，或 `python3`／`python` 均无法启动（工作区零写文件）。
- `init_failed`：**最后一次** `--init` 回执（经过解释器回退之后）不完整（未得到干净的 exit-0 `ok: true` 且 `tmpB64`／`tmpDir` 完整）——只走安全 `--cleanup`，绝不调用 `tools.write` 或 `--run`；首次回执只决定是否回退，最终校验、`unknownReceipt` 与「缺少数字退出码（`missing numeric receipt`）」文案只读最后一次回执。回执缺数字退出码时按解析出的 `tmpDir` 绑定 `--init-dir=<hex>` 清理。
- `runner_pending`：`ok: false, pending: true`，`stage: "runner_pending"`，带 `taskId`、`stateFile`、`interpreter` 与 `resumeHint`（`--run` 另有 `configPath`；`--run` 转后台本身就是解码任务，不要传 `resumeInit`）——`tools.bash` 回执为 `data.status: "background"`，**不算失败**：后台任务仍在跑，本段不并发跑清理。三处后台分支统一展开同一段「只报告本次实际观察到的残留」说明（回退解释器尝试的残留以 `cleanupFailed: true`／`cleanupError` 上报，绝不并发运行 `--cleanup`）。**用数据续跑：**等后台任务确认结束后再调用第 3 段，并传入 `inputs.resumeInit = { taskId, stateFile, interpreter, tmpDir, tmpB64 }`（原 `taskId` 必传，第 3 段自己通过 `tools.task_query` 复核）；不要简单重跑第 3 段。
- `inputs.resumeInit` 校验口径：`taskId` 非空字符串、`stateFile` 必须符合 pending 状态文件名格式（拒绝路径遍历）、`interpreter` 只能是 `python3` 或 `python`、`tmpDir`／`tmpB64` 非空字符串；`tmpDir` 必须是系统临时目录直接子目录且前缀 `gemini_cover_`，`stateFile` 为普通单链接文件且 token 与 `.owner.json` 一致，`tmpB64` 精确等于 `<tmpDir>/cover_b64.txt`。任务仍在 running／queued／状态未知时再次返回 `runner_pending` 且零写入；succeeded 且全部校验通过才直接带 `--init-dir=<hex(tmpDir)>` 执行 `--run`；failed／canceled 或数据不符先做绑定该目录的 `--cleanup`，清理成功后才回落到全新 `--init`。
- `resume_unverified`：`code` 取 `resume_invalid`（`resumeInit` 结构非法）、`task_query_unavailable`（宿主没有 `tools.task_query`）或 `task_query_failed`（查询抛错/被拒/无状态）——零写入、零 `--init`、零 cleanup；不得自动重试（核对返回数据或重新发起已确认的新运行）。
- `resume_cleanup_failed`：`code: "cleanup_failed"`、`cleanupFailed: true`／`cleanupError`、`taskId`／`stateFile`——后台 init 任务 failed／canceled 或数据不符时，绑定该目录的 `--cleanup` 无法确认成功；此状态下**绝不重新 init**，请按文案手动检查并清理该私有目录。
- `cleanupFailed` / `cleanupError`：所有初始化尝试、运行与清理尝试的 `residual` 行合并上报；运行器已启动但 `--init` 回执缺少私有目录句柄（无 `--init-dir=<hex>`）时清理无法执行，上报 `cleanupFailed: true`，`cleanupError` 提示核对工作区状态文件 `<STATE_REL>` 与系统临时目录的 `gemini_cover_*` 并手动清理（绝不报成功）。
- 回执解析：`parseReceiptObj` 先对整行做 `JSON.parse`，失败时用识别字符串与转义符的边界扫描（跳过字符串内的 `{`／`}`）提取第一个完整 JSON 对象——路径中含单独 `{`／`}` 或有效 `{"ok": true, ...}` 结果后粘连 `residual: ...` 诊断时仍能正确解析并保留 `result.files`，残留单独以 `cleanupFailed` 上报。
- 终止类回执：元数据或分片 `evaluate` 收到终止回执（拒绝、拒批、人工接管或行首 `JS_DIALOG` 前缀）时，在任何结果解析前返回 `ok: false`、`stage: "needs_human"` 或 `stage: "terminal"`、`terminal: true`、`code`（`dialog`／`retry_refused`／`tab_missing`／`needs_human`）、`needsHuman`。
- 普通失败：`ok: false` 带失败偏移与固定原因（不回显原始异常）；任何校验失败都不写盘。
- 运行器约束：`--run` 只接受位于已核验私有目录内、名为 `run_config.json` 的普通单链接文件（必须带 `--init-dir`，否则返回 5 并保留路径；未通过校验的配置被保留并报 residual，不删除）；清理（`--cleanup` 与 `--run` 的 `finally`）先检查目录内配置：发现无法核验的 `run_config.json` 时**保留目录与状态句柄**并报 residual（`config path is not a verified run_config.json inside this run's private directory; preserved for manual inspection: <path>`），不先删目录；解码子进程超时 240 秒：超时先 `SIGTERM` 给 10 秒宽限期、仍不退出再 `kill`，随后父进程读取私有目录内 `out_plan.json` 日志、按 (dev,ino) 身份只清理未提交占位与 `.part` 临时文件（绝不按文件名；已提交文件保留），输出一行 JSON `{"ok": false, "error": "decode timed out after 240s", "partial": <bool>, "files": [{"file": "<已提交路径>"}], "residual": ["<固定残留文案>"...]}` 并以 7 退出——`partial` 在 `files` 非空时为真；`files` 元素只带 `file`（无 `w`/`h`）；`residual` 列出保留现场需人工检查。`cover_tools.py` 仅当 `--journal` 参数（`--journal=<path>`）指向已核验私有目录内的 `out_plan.json` 才接受（否则 `ok: false` 且零写入；绝不写入 `outDir`）；保存失败且临时文件身份不符时保留现场并附带固定 `residualTemp` 字段（不回显非自有内容）。`SIGTERM` 处理是 best-effort（卡在原生调用时可能仍被 kill，由 journal 兜底清理）。
- 成功时以 `result.files` 的实际路径（可能带 `-N` 后缀）为下游唯一可信路径。解码超时回执的 `files` 为 `[{"file": path}]`（不含 `w`/`h`，journal 只记录已提交路径）。
