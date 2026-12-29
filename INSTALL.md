# 安装与使用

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

默认检测不会执行修改。如果确实需要调整文字，可以使用 [编辑指南](docs/editing.md) 中的预检、用户确认、另存新副本和前后复检。没有内置的生成改稿模型；由你决定内容和是否采用建议。

## 常见问题

| 遇到的问题 | 做什么 |
|---|---|
| 找不到 python 或 docx | 检查 Python 是否加入 PATH，在同一个解释器上运行 `python -m pip show python-docx`。 |
| 没有弹出浏览器 | 程序默认不启动浏览器。按终端路径手动打开本地报告。 |
| PDF 输出失败或显示异常 | 先打开 HTML，再检查终端提示、摘要中的 `pdfError` 和本机中文字体。 |
| 没有可分析的正文 | 核对文件格式、正文长度和统计范围；不能把空结果读作 0%。 |
| 是否需要 AI Agent | 不需要。推荐直接运行本地启动脚本，以减少文稿接触其他软件的机会。 |

已经安装后，无需下载训练数据、模型或外部检测客户端。安装与执行分别是两个过程；程序正常运行并不意味着对你的文稿具有经过证实的准确度。
