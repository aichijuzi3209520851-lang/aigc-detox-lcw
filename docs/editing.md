# 可选编辑与前后复检

新增的全称判断（如把列举改成“各项都明显……”）可能扩大结论。章节审阅遇到能识别的这类候选会整段保留，请作者核对逐项依据，或改回原有限定。另一项论断后的引用不能用来证明前一项。两类核对都是提示，不能替代原始研究材料。

如果你只想看看自己的文章是否有需要复读的地方，完成默认自检就可以。下面是另一条**需要明确确认**的工作流程，适用于希望对具体措辞作调整的 Word 用户。原稿始终保留。

## 按章拟改和审阅

在真实安装源目录的 PowerShell 运行。所有示例中的原稿、材料、计划、预检和副本路径均须替换为本次文件，新建的文件不能与已有文件同名。

```powershell
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$r = python -B scripts/lcw_chapters.py prepare "原稿.docx" --comments --out-dir report | ConvertFrom-Json
if ($LASTEXITCODE -ne 0 -or -not $r.reviewPath) { throw '请核对改前报告' }
$r | ConvertTo-Json -Depth 6
```

1. 打开 `$r.reviewPath`。核对改前 HTML/PDF 的范围与章节。文稿指纹就像快递单号，用来核对你审过的文件和稍后处理的文件是否相符。审阅编号取非空非表格段，从 1 开始，标题也占号。未纳入的段落不会自行进入计划。少于 24 个非空白字符的正文若含材料缺口，会单独提问并标注不计分。
2. 逐节看原文、候选、理由、核查项和需要作者回答的问题。每个章节包以 4,000 个非空白字符为目标，整段不拆，过长段单独成包。相邻文字仅作参考，不重复计入。报告中的短片段和编辑所用完整段落有不同用途。保留项可展开阅读。手动换行、制表符所在的候选段留给作者处理。
3. `--comments` 可省略。它会另存一份带段落批注的审阅稿，跳过的复杂结构列在页面上。不要把这份审阅稿当成后续命令的原稿。未保存的浏览器选择在刷新后可能丢失。
4. 在页面逐项选择或批量处理本节尚未决定的项目。单项拒绝优先。所有可改项都作出决定后点击“导出审阅决定”，在本机保存 `审阅决定.json`。该文件只含审阅指纹和段号。用实际下载路径生成计划。

```powershell
python -B scripts/lcw_chapters.py select "原稿.docx" $r.folder --decisions "审阅决定.json" --out "修改计划.json"
```

若作者已通过对话明确给出了整套选择，也可不用下载文件。以下为合成操作示例，假设作者接受其余拟改项、拒绝第 3 段。只能选择 `$r.suggest` 中的段号。也可用 `--accept 2 5 --reject 3` 逐项列全。

```powershell
python -B scripts/lcw_chapters.py select "原稿.docx" $r.folder --expected-review-sha256 $r.reviewSha256 --accept-all --reject 3 --out "修改计划.json"
```

两条 select 命令只选一条。`NO_EDITS` 表示原稿不动，不能把空计划交给 apply。`PREFLIGHT_REQUIRED` 时直接进入下文第 2 步。选择、预检和最终授权是三件事。缺章节包、审阅页内容变动、错版、遗漏或重复选择都需重新核对，不得用旧选择套新内容。

### 单独查看助手的拟改

助手先通读授权的正文与上下文，独立给出“保留、待问、拟改”之一。独立拟稿时只给助手原文、章节及可用材料，不展示规则建议、分数或他人的候选。先读[复杂段落策略](润色策略指南.md)。对明确指代的建议，可在每条 suggestions 中加一项，例如 `"anchors": ["实验组", "对照组"]`，程序核对这些措辞逐字存在于该段原文和拟改。它们不等于材料证据，与 evidence 分开。缺少指向依据时提问，不能为通过检查编造锚定词。

```powershell
python -B scripts/lcw_chapters.py prepare "原稿.docx" --notes "材料与意见.json" --notes-only --out-dir report
```

此模式要求 reviewedParagraphs 完整、顺序一致。助手未指定修改的段落不再自动补上本地候选，材料缺口仍会提示。省略 --notes-only 沿用原有合并模式。若引号内的原文变化或“必要的”“至多”等部分限定词减少，会退回待核。任何自动检查都不能保证语义相同。

### 用真实材料补充建议

先运行一次 prepare。需要助手通读时，必须获准读取当前论文及相关资料。下例为字段示意，按实际原稿填写，只保留用到的列表。保存为独立 UTF-8 JSON，再运行带 `--notes` 的 prepare，使用本次新目录重新审阅。不要编辑已生成的包。

```json
{
  "sourceSha256": "填写本次 prepare 输出的 sourceSha256",
  "reviewedParagraphs": [2, 3, 5],
  "evidence": [
    {"paragraphId": 2, "claim": "原段中的完整论断", "source": "作者提供的记录名称", "locator": "页码或表格行号", "excerpt": "原始摘录"}
  ],
  "questions": [
    {"paragraphId": 3, "sourceText": "整段原文", "reason": "缺少比较依据", "question": "请提供两组的原始记录和对应条件。"}
  ],
  "suggestions": [
    {"paragraphId": 5, "sourceText": "整段原文", "replacementText": "拟改后的完整段落", "reason": "具体表达问题及处理理由", "checks": ["需要逐一核对的对象、条件和结论"]}
  ]
}
```

```powershell
$r = python -B scripts/lcw_chapters.py prepare "原稿.docx" --notes "材料与意见.json" --out-dir report --protect-terms "需保护的术语" | ConvertFrom-Json
if ($LASTEXITCODE -ne 0 -or -not $r.reviewPath) { throw '请检查材料、原文和段号' }
```

- `reviewedParagraphs` 用于声明已按顺序通读的全部纳入段号，须和索引一致。仅补局部材料时省略，不能声称已完整通读。程序能核对编号，无法证明实际阅读。
- 材料须对应原段的具体论断。来源和位置作为文字保存，不自动打开。摘录只供核实，不自动写入正文。命中材料索引仍需检查原始证据，尤其是比较对象、时间和限定词。缺记录时明确向作者提问，当前段不动。
- 原段文字从包内 `sourceText` 取。一个段号最多提供一个建议或问题。其他段仍保留本地判断。拟改不能覆盖未解决的材料缺口。只将作者指定的专业术语传给保护参数。整段建议保留章节称谓、事实、数值、单位和引文，语义提醒须逐项处理。
- 章节计划每次都要携带原预检和确认前的摘要。执行后检查流程收据中的 `chapterReview`、`authorReviewStatus`，并按 [复检说明](../references/workflow.md) 区分报告齐全、作者待审和材料待补。第三方记录见 [报告格式](report_format.md)。

## 1. 已有手工计划时

直接有确切的原句和拟改句时，也可沿用下面的手工流程。只改经作者核实确有必要的内容。请先阅读 [润色策略指南](润色策略指南.md)。

在本机新建 UTF-8 的 `修改计划.json`，记录候选原句和拟替换文字，完整预检后再集中确认：

```json
[
  {
    "sourceText": "示例中使用的纸片质量是 18 mg。",
    "replacementText": "示例纸片重 18 mg。",
    "protectTerms": ["mg"]
  }
]
```

这是本说明专门编写的**合成格式示例**，没有真实测量含义。实际计划必须和原稿一致。预检会阻断数字、常用单位组合、引用和保护术语等变化；如果同句多次出现，需核对定位，可使用从 1 开始计数的整数 `occurrence` 指明所需位置，不能靠猜测替换。研究数字、引用或事实确需更正时，请由作者本人根据原始记录手动编辑；复检会列出相应变化。

## 2. 预检，不改稿

在项目根目录运行：

```powershell
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$pre = python -B scripts/lcw_edit.py dry-run "原稿.docx" "修改计划.json" --track-changes --out-json "预检.json" | ConvertFrom-Json
$pre | ConvertTo-Json -Depth 12
if ($LASTEXITCODE -ne 0 -or -not $pre.preflightSha256) { throw '请先检查预检结果' }
```

核对每条预检结果。任一替换不能匹配、定位有冲突、涉及 Word 管理内容或检测到事实变化时，应用阶段会拒绝整个计划，不输出部分改稿。请先解决问题再重新预检。若提示 `protected_word_structure`，说明修改触及自动域、超链接、上下标、已有修订、脚注等结构。缩小替换为普通文字，或由作者在 Word 中处理该结构；同段其他普通文字仍可编辑。必要时使用 `--protect-terms` 自定义需要保留的术语，或 `--out-json` 将预检结果另存本地文件。预检通过不代表语义正确，也不代表用户已经授权应用。新增 `semanticWarnings` 仅提示否定、确定性、增减、适用条件、因果与相关等词语线索出现次数的变化；须结合完整原文人工核实，既不是语义等价证明，也不是新的自动阻断规则。rc6 的 `quantityAssociationWarnings` 识别同段、上下文唯一匹配的单数值分句之间可能发生的数值交换，列出分句号和改前改后数值。它不自动阻断修改、不自动更正，不证明语义等价；应由作者逐项明确核对。重复或改写幅度较大的上下文、跨分句指代等仍可能漏报。预检会给出 `sourceSha256` 与 `planSha256`：这两个文件指纹用于核实之后执行的仍是刚才审过的原稿与计划。

## 3. 经明确确认后另存副本

只有作者真正确认了具体计划，才执行：

保留预检时的 PowerShell 会话和 `$pre`。向作者展示拟修改内容、位置和全部提醒，确认后使用原先保存的摘要。若记录已过期或会话丢失，请重新预检、确认。执行后核实 `preflightVerified` 和 `preflightPinned` 均为真。

```powershell
python -B scripts/lcw_edit.py apply "原稿.docx" "修改计划.json" --out "修改后-待复核.docx" --confirmed --track-changes --preflight "预检.json" --expected-preflight-sha256 $pre.preflightSha256
```

`--confirmed` 是执行确认标记，不代替用户对修改内容的实际同意。输出必须是一个新的 Word 文件名。新版 CLI 要求传入上一步生成的预检记录。两步保持相同的修订开关及保护词。需要不带修订的副本时，两步均去掉 `--track-changes`。预检记录按新文件保存，不覆盖旧记录。记录只能校验内容和执行选项，作者确认仍须在应用前取得。

### 旧命令迁移

仅传 `--confirmed` 或只传一个指纹会被拒绝。旧自动化程序暂可同时传入 `--expected-source-sha256` 和 `--expected-plan-sha256` 校验两个旧文件。该方式不能验证保护词与修订开关，建议迁移到 `--preflight`。正常交付时核对 `preflightVerified`。直接 Python 调用由调用方负责确认，不应把内部函数作为免确认的编辑入口。

同段多个非重叠替换按原始位置预演。除逐项提示，还要阅读 `combinedParagraphs` 中组合后的变化。遇到冲突、计划变化或作者改选项目时应更新候选，重新预检并复核差异。未经作者确认不得生成修改稿。

## 4. 交付完整闭环及前后对比

执行上一步的 `apply` 后，程序先对原稿检测并生成 HTML/PDF，确认成功才另存副本；随后对新稿独立检测并生成 HTML/PDF，再比较前后事实及本地风格提示。默认输出到新副本所在目录的 `report/日期时间/`，指定 `--reports-dir` 可改变保存位置：

- 改前报告：`写作自检报告.html`、`写作自检报告.pdf`、`摘要.json`。
- 改后报告：同样三份文件，依据实际新稿重新生成，而非复用原报告。
- `前后对比.html` 可查看检测覆盖、两份逐段报告，以及可展开的正文前后对照（删改高亮；近似按段对齐，表格变化单独展示，含表格位置及复核提示）；`前后对比.json` 包含详细差异。
- `流程结果.json` 记录各报告实际路径、文件指纹、复核状态及失败阶段（若有）。

只有退出码为 0 且 `workflowStatus=COMPLETE` 才表示交付产物齐全。改前报告失败不执行编辑；改后报告或对比失败则保留已产生的新稿和报告，并返回非零退出及 `INCOMPLETE`。不要重复修改，可用下面的命令为已有的原稿与修改稿重新生成完整报告，两个输入文稿都保持不变：

```powershell
python -B scripts/lcw_workflow.py "原稿.docx" "修改后-待复核.docx"
```

前后复检提供风格提示分变化及事实差异，**不以分数下降为合格标准**。阅读差异后手动逐段核对，尤其是数值对应的对象、单位、引文支持的主张、实验条件和结论方向。脚本无法检验所有事实或逻辑。复核状态 `REVIEW` 表示当前护栏未触发额外事实异常；`CHECK` 表示需要进一步核对；`FACT_CHANGE` 表示检测到受保护内容丢失等差异。状态与流程产物是否齐全是不同概念，均不证明写作质量或检测通过。独立技术工具 `lcw_review.py` 仍可只输出 JSON 差异，不能替代完整报告闭环。可看[五组完整合成实测](合成编辑复检示例.md)。

原稿、计划、修改稿和复检 JSON 都可能含私人原文及历史修改内容，请按 [隐私说明](../PRIVACY.md) 保管。第三方 AI 或 Agent 不属于本工具的离线运行边界。


RC10 隔离候选：普通模式下，若一段缺依据，作者看到的问题仍须处理；与缺口分开的完整句可能附只读预览，不属于拟改，不随批量选择写出。独立助手模式不混入这种本地预览。将相关/推测提高为因果/证实的拟稿可能被退回核实；没有提醒不代表为事实背书。
