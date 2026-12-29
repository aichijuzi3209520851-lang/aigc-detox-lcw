# 来源、致谢与许可说明

LCW 中文写作自检由爱吃橘子（lcw）整理开发。感谢分享方法、代码和研究资源的作者。此处仅记录来源，不意味着原作者参与、认可、认证或担保本产品。

## 源码与方法来源

本项目继承过以下公开项目的方法或部分代码。保留既有许可及署名；当前公开包包含本地检测报告、用户确认后的可选编辑辅助、事实核对与前后复检代码；不包含外部平台连接或内置语言模型。

| 作者/项目 | 来源 |
|---|---|
| HoneyMeta / ai-check-skills | <https://github.com/HoneyMeta/ai-check-skills>（本地文本信号、报告方案与事实保护） |
| redbaronyyyyy-eng / humanizer-zh-academic | <https://github.com/redbaronyyyyy-eng/humanizer-zh-academic>（中文表达特征研究） |
| free-revalution、Thundercup / AIGC-Detector-Pro | <https://github.com/free-revalution/AIGC-Detector-Pro>（诊断维度参考） |
| ZyhSechub / chinese-thesis-workbench-skill | <https://github.com/ZyhSechub/chinese-thesis-workbench-skill>（报告优先流程及使用边界参考） |
| Yezery / aigc-down-skill | <https://github.com/Yezery/aigc-down-skill>（历史方法对照） |

原有署名和许可文字见 [LICENSE](LICENSE)。上游项目各自的授权按相应原始版本的许可处理；本项目附有非商业使用条款，不应将整体发行称作“无附加限制的标准 MIT 许可”。本项目的非商业附加条件仅适用于 lcw 原创项目材料，不限制上游 MIT 材料已有的权利。涉及再分发、改编或其他用途时，请核对相应许可和授权范围。

## 历史研究资源（本包不分发数据或模型权重）

早期研究曾对公开已知来源文本与独立模型进行试验。下列许可为既有研究记录中的来源标注，需结合对应版本与子集条件核对。当前公开版仅用本地规则计算，以下资源皆非运行依赖，未随包分发原始语料、训练组合权重或辅助模型。

| 资源 | 来源及原记录中的许可 |
|---|---|
| 南哲、李硕、王燕凤，MGRD V4 | [Data DOI](https://doi.org/10.57760/sciencedb.33718)，CC BY-NC 4.0 |
| Guo 等，HC3-Chinese | [数据页面](https://huggingface.co/datasets/Hello-SimpleAI/HC3-Chinese)，CC BY-SA 4.0；另查[子集版权说明](https://github.com/Hello-SimpleAI/chatgpt-comparison-detection#dataset-copyright) |
| Li 等，CSL | [项目](https://github.com/ydli-ai/CSL)，Apache 2.0 |
| AIGC_detector_zhv3 | [模型卡](https://huggingface.co/yuchuantian/AIGC_detector_zhv3)，原记录标注 Apache 2.0 |
| Wenzhong-GPT2-110M | [模型卡](https://huggingface.co/IDEA-CCNL/Wenzhong-GPT2-110M)，原记录标注 Apache 2.0 |

训练来源组合的再分发许可尚未完成独立核定，因此不提供相关权重。旧模型评估与当前本地规则得分的口径不同，不将早期试验成绩作为本发行版的准确度依据。

## 安装依赖

本软件使用 [python-docx](https://pypi.org/project/python-docx/) 读取 Word 文件，以及 [ReportLab](https://pypi.org/project/reportlab/) 生成 PDF。依赖由使用者单独安装，适用各自的许可证；不会随源码包复制其二进制文件。
