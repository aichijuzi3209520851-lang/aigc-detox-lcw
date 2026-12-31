# 安装与使用

## AI Agent 自动安装

### 新手：复制仓库链接，一次配置

打开你正在使用的 Agent，把 [README 中的一句话安装提示词](README.md#一句话安装让-ai-agent-帮你配置) 整段复制发送。Agent 必须能访问本机终端和文件系统；纯网页版聊天、仅云端执行的环境不能替你安装 Windows 本机技能。

### 各客户端的接入位置

以下是历史安装指南中的候选路径；Windows 本机已发现七个历史接入位置及旧版技能，但当前公开版的每款客户端新会话识别仍须现场验收。路径约定会随版本改变，优先使用当前客户端的原生 Skill 安装入口或经验证的目录，**不能仅凭文件夹存在就报告安装成功**。

| AI 客户端 | 优先检查的用户级 Skill 位置（`~` 表示用户主目录） | 建议 |
|---|---|---|
| **Codex (OpenAI)** | `~/.agents/skills`、`~/.codex/skills` | 检查当前 Codex 的 Skills 列表与工作区设置。 |
| **Claude Code** | `~/.claude/skills` | 用户级安装，核实 Skill 可用。 |
| **DSH (DeepSeek Harness)** | `~/.dsh/skills` | 确认使用当前安装实例对应的目录。 |
| **TRAE 国内版 / 国际版** | `~/.trae-cn/skills` / `~/.trae/skills` | 先识别客户端版本，再确定正确的目录。 |
| **ZCode** | `~/.zcode/skills`、`~/.agents/skills` | 以当前版本能实际识别的位置为准。 |
| **WorkBuddy** | `~/.workbuddy/skills` | 若有原生导入功能，优先使用。 |
| **OpenCode** | `~/.config/opencode/skills`、`~/.agents/skills` | 核实本机的技能搜索位置。 |
| **Cursor / 其他** | `~/.cursor/skills`、`~/.agents/skills` | 检查是否支持 Agent Skills；不同版本不作保证。 |
| **豆包 Doubao** | `~/.agents/skills` | 仅限支持本地终端及技能加载的客户端。 |

本项目当前 Skill 的实际 ID 是 **`lcw-writing-check`**，显示名称是「橘子中文写作自检」，简称「小橘」。仓库地址、CLI 脚本名继续保持兼容；不要将仓库名 `aigc-detox-lcw` 或历史版本的 Skill ID 当成新版 Skill ID。

### 给 Agent 的安装流程（由 AI 执行，不用用户手敲）

1. **确认能力和环境。** 确认当前客户端、真实本机操作系统、用户级 Skill 目录以及 Python 3.11+。如果只能访问远程环境或无法写入本机，说明限制，不假称已装。不得要求管理员权限或禁用安全设置。
2. **取得完整项目。** 从本仓库下载最新 main 或通过 `git clone` 获取（见下面命令），固定保存在一个用户拥有、非同步的本地目录。若已存在安装，先核对 Git remote、工作树、版本和 Skill ID；勿覆盖或删除旧版本、用户修改或其他同名技能。读取根目录 `README.md`、`INSTALL.md`、`SKILL.md` 与依赖清单，再执行。不要执行旧版本的 `scan/features` 命令。
3. **配置依赖。** 优先创建独立 Python 虚拟环境并安装 `requirements.txt`（安装时可能联网）。记录该环境解释器的绝对路径。运行 `--version`，失败时定位实际缺少的依赖。不需要安装模型、配置 API Key 或启动服务。
4. **安装 Skill。** 确认 `SKILL.md` frontmatter 中 `name: lcw-writing-check`；使用原生导入、链接或按客户端要求复制完整工程到 `<当前客户端技能目录>/lcw-writing-check/`，确保 `SKILL.md`、`scripts/`、`configs/`、`docs/` 和 `requirements.txt` 均可读。优先考虑共享一个稳定的源目录，通过 Windows junction 或 macOS/Linux 符号链接给各客户端使用；如果客户端不接受链接，按其支持的导入或复制方式操作。旧版技能如造成歧义，先报告，只有用户明确确认才能归档或移除；不覆盖旧版。
5. **实测一次。** 启动当前客户端 Skill 刷新或重新开会话，检查 Skill 目录/列表能否识别该 ID；对仓库附带的合成演示文稿运行 `detect`，核实终端实际成功、HTML 可打开且 PDF 非空、摘要包含 `totalChars`、`fragmentCount`、`styleScore`。不拿用户真实论文试装。从实际源路径运行，传入普通本机输出目录，避免将输入/输出路径设在重解析链接或同步目录中。
6. **交付安装结果。** 告知用户实际源目录、Skill 注册位置、Python 解释器、当前版本、实测报告路径、是否需要刷新，及 [使用须知](DISCLAIMER.md)、[隐私说明](PRIVACY.md)。区分“文件已安装”“命令实测成功”“新会话已识别”，任何未验证的项目必须清楚标注。用户以后说“小橘”时要打开本 Skill 的真实入口，而不是凭记忆伪造报告。

### 命令参考：Windows（PowerShell）

以下示例用于**全新安装**，目录存在时先检查并停止，避免覆盖：

```powershell
$src = Join-Path $HOME '.juzi-tools\lcw-writing-check'
if (Test-Path -LiteralPath $src) { throw '已有安装，请先核对版本' }
git clone https://github.com/aichijuzi3209520851-lang/aigc-detox-lcw.git $src
if ($LASTEXITCODE -ne 0) { throw '下载失败' }
Set-Location -LiteralPath $src
python -m venv .venv
if ($LASTEXITCODE -ne 0) { throw '创建 Python 环境失败' }
$python = Join-Path $src '.venv\Scripts\python.exe'
& $python -m pip install -r requirements.txt
if ($LASTEXITCODE -ne 0) { throw '依赖安装失败' }
& $python -B scripts/aigc_detox_lcw_scan.py --version
if ($LASTEXITCODE -ne 0) { throw '版本检查失败' }
& $python -B scripts/aigc_detox_lcw_scan.py detect 'examples/合成演示文稿.docx' --out-dir (Join-Path $src 'report')
if ($LASTEXITCODE -ne 0) { throw '检测失败' }
```

如果系统没有 Git，可以用 GitHub **Code → Download ZIP** 并把完整解压目录放到约定的本机位置。没有 Python 时先从可信来源安装 Python 3.11+；如无法安装，告诉用户哪个步骤被阻断，不自行修改系统权限。

对于已确认支持目录扫描和 junction 的客户端，以 Codex 候选目录为例：

```powershell
# 先确认当前 Codex 确实读取该目录，其他 Agent 换成已核实的对应目录。
$skillRoot = Join-Path $HOME '.agents\skills'
$target = Join-Path $skillRoot 'lcw-writing-check'
if (Test-Path -LiteralPath $target) { throw '目标已存在，请先检查' }
New-Item -ItemType Directory -Path $skillRoot -Force | Out-Null
New-Item -ItemType Junction -Path $target -Target $src
Get-Content -LiteralPath (Join-Path $target 'SKILL.md') -TotalCount 8
```

这只是安装位置示例，接下来必须检查 Skill 在新对话中实际被识别。若客户端支持原生导入 Skill，优先导入该目录。macOS/Linux 可对应使用 `python3 -m venv .venv`、`.venv/bin/python` 与 `ln -s`，但本发行版未在这些系统和所有客户端完整验收。

### 安装后怎么唤醒

新开一个对话，先问：“请调用 lcw-writing-check（橘子中文写作自检），用合成演示文稿检查是否正常。”取得实际报告后，日常只需要说：

```text
小橘，帮我降低一下这个文章的 AI 率或者 AIGC 率。
本机文件路径：D:\论文\初稿.docx
```

仅检查时使用原有 detect 入口。希望改善 DOCX 写作时，先按 [章节指南](docs/editing.md) 用 `prepare` 生成改前报告、审阅页和章节包，通读核对后再选择、预检、确认、另存新稿并复检。文章和研究材料须由作者明确指定，不读旧文。请作者亲自核实最终稿，不承诺任何检测结果。

测试 rc10-dev1 时请在独立副本目录执行 `python -B scripts/lcw_doctor.py` 核对版本，无需切换当前客户端。用 `python -B scripts/lcw_chapters.py prepare "原稿.docx" --notes "材料与意见.json" --notes-only` 独立查看助手意见。缺少逐段通读声明时先按[指南](docs/editing.md)核对范围。移除 --notes-only 沿用合并模式。正式安装仍以 rc8 为准。

在实际安装源目录验收 rc8 的章节入口。此命令只用随包虚构示例，示例有待补问题，可能没有可接受的替换。

```powershell
python -B scripts/lcw_doctor.py --clients
python -B scripts/lcw_chapters.py prepare "examples/合成演示文稿.docx" --comments --out-dir report
```

确认版本、解释器和 `currentSource`。打开终端给出的 `reviewPath`，检查章节、提问、逐段 HTML/PDF 与单独的批注副本。需要实际演练整套另存流程，可运行 `python -B benchmarks/evaluate_chapters.py report/合成验收新目录`，目标目录须全新。演练只对程序内置的虚构文本模拟选择。远端 main 可能还没有本地候选功能，升级时先看 `--version`，不要用旧文件覆盖候选。

也可以说“小橘，只出报告，不改稿”或“小橘，对比修改前后的文字和事实变化”。**不用上传论文给维护者；** 若 Agent 本身需要读取文稿或调用云模型，先说明其数据处理方式并取得必要授权。

### rc8 只读诊断与迁移

在实际项目根目录运行 `python -B scripts/lcw_doctor.py` 检查解释器、技能 ID、版本和核心模块。加 `--clients` 后，只核对上表候选目录中的新旧两个技能名称。结果包含本机路径，不要公开发送。文件和依赖正常时 `ok` 为真。若 `otherSources` 非零，先查明哪些入口仍指向另一目录。客户端是否已识别仍要开新会话验证。

Windows 上已用目录联接部署旧版时，可用以下命令预览。请将示例路径替换为实际路径。先运行新版的合成检测，核实目标后加 `-Mode Switch` 切换单个入口。需要回退时使用相同路径与 `-Mode Restore`。该工具只处理与指定来源一致的目录联接，保留旧工程与备份，不动普通目录、陌生来源和同名冲突项。遇到权限错误请停止，勿更改系统安全设置。

```powershell
./tools/switch_skill.ps1 -SkillsRoot (Join-Path $HOME '.agents\skills') -PreviousSource 'D:\示例\旧版'
```

多个客户端共用一个旧目录时可批量预览。先在一个客户端实测单次切换，核实新会话识别后，再将其他入口的 `Check` 改为 `Switch`。已切换的客户端不需要重复迁移。

```powershell
$old = 'D:\示例\旧版'
foreach ($client in '.agents','.codex','.claude','.dsh','.trae-cn','.zcode','.workbuddy') {
    $root = Join-Path $HOME "$client\skills"
    if (Test-Path -LiteralPath (Join-Path $root 'aigc-detox-lcw')) {
        ./tools/switch_skill.ps1 -SkillsRoot $root -PreviousSource $old -Mode Check
    }
}
```

### 如何更新或排查

- 复用一个源目录的多个 Agent 可共享更新：确认本地工作树干净、remote 正确后，再由用户明确发起更新，使用 `git pull --ff-only` 并重新验证依赖、合成示例和 Skill 识别。复制安装则须以客户端支持的方式更新副本。不要自动覆盖旧版。
- Agent 没找到 Skill：先查真实客户端版本和注册位置、`SKILL.md` 的 ID、可读权限，以及是否需要刷新或重启。读得到文件不等于客户端完成注册。
- 能找到 Skill 但运行失败：检查实际调用的虚拟环境解释器是否安装了 `python-docx` 和 `reportlab`，并从真实项目目录运行；显示输入或输出目录错误时改用普通本机目录。
- 客户端不支持本地 Skill 或没有本机权限：保留普通用户的一键检测和命令行使用方式，无须修改客户端或使用未经验证的插件。

## 1. 准备环境（Windows）

建议使用 Python 3.11 或更新版本。下载或取得完整项目后，解压到自己有写入权限的文件夹。打开该文件夹，在 PowerShell 运行：

```powershell
python --version
python -m pip install -r requirements.txt
python -B scripts/aigc_detox_lcw_scan.py detect --help
```

安装依赖可能访问所配置的软件包索引。**无需填写论文、绑定账号或提供 API Key。** 不要把你的文稿夹打包到安装命令里。

需要在隔离网络的电脑安装时，可以在获准联网、操作系统与 Python 版本匹配的电脑下载依赖包：

```powershell
python -m pip download -r requirements.txt -d wheels
```

把下载的 wheels 目录和项目一起转移到目标电脑，核对软件来源后运行：

```powershell
python -m pip install --no-index --find-links wheels -r requirements.txt
```

依赖准备完成后，检测可在断网环境运行。若使用系统自己的第三方依赖镜像，请遵循所在单位的软件与安全规定。

## 2. 日常使用

- **最简单：**双击 `本地检测.cmd`，在弹窗中选文件；也可以拖一个 DOCX/TXT/MD 文件到脚本上。TXT/MD 请使用 UTF-8 编码。
- **命令行：**在项目目录运行：
  ```powershell
  python -B scripts/aigc_detox_lcw_scan.py detect "你的输入.docx"
  ```
- 如需指定输出目录，或纳入表格内容：
  ```powershell
  python -B scripts/aigc_detox_lcw_scan.py detect "你的输入.docx" --out-dir report --include-tables
  ```
- 系统会在终端显示本次本地报告路径。打开 HTML 或 PDF 阅读；不要用旧报告代表本次结果。

首次体验建议先使用随包提供、明确是虚构内容的 [合成演示文稿](examples/合成演示文稿.docx)，不必拿自己的论文试。看到报告文件能够打开，原文可以核对，才说明程序能运行。短样例只能验证流程，不能检验识别准确性。

## 3. 安装完成后请先读（每次实际运行也会显示提醒）

默认检测只读，提供阅读提醒，不作身份或学术不端鉴定。可选编辑须先确认具体修改计划，另存新 Word 副本，再比较事实及风格提示变化。请自行通读全文、核对事实并确认最终稿；可能误报和漏报，不保证准确性或任何检测结果。附带的本地命令不上传文稿，不向维护者发送数据；若另用外部 AI/Agent 生成润色建议，其自身数据政策单独适用。详见 [隐私说明](PRIVACY.md) 与 [使用须知](DISCLAIMER.md)。

## 4. 可选编辑与复检

默认检测不会执行修改。如果确实需要调整文字，可以使用 [编辑指南](docs/editing.md) 中的预检、用户确认、另存新副本、改前/改后 HTML/PDF 报告与前后对比。已有修改稿可用 `lcw_workflow.py` 只读补检。没有内置的生成改稿模型；由你决定内容和是否采用建议。

## 常见问题

| 遇到的问题 | 做什么 |
|---|---|
| 找不到 python 或 docx | 检查 Python 是否加入 PATH，在同一个解释器上运行 `python -m pip show python-docx`。 |
| 没有弹出浏览器 | 程序默认不启动浏览器。按终端路径手动打开本地报告。 |
| PDF 输出失败或显示异常 | 先打开 HTML，再检查终端提示、摘要中的 `pdfError` 和本机中文字体。 |
| 没有可分析的正文 | 核对文件格式、正文长度和统计范围；不能把空结果读作 0%。 |
| 是否需要 AI Agent | 不需要。也可按上面的 Agent 自动安装方式接入；直接本地脚本可减少文稿接触其他软件的机会。 |

已经安装后，无需下载训练数据、模型或外部检测客户端。安装与执行分别是两个过程；程序正常运行并不意味着对你的文稿具有经过证实的准确度。
