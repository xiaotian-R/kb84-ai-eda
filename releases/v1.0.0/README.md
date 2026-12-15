# KB84 v1.0.0 下载

本页归档的是已经完成的 V1.5 设计。要让 AI 从零自主设计，请使用[独立需求包](../../reproduce/README.md)。

硬件 V1.5 与固件 RevC 配套。下列五份 ZIP 各自包含授权说明，解压时保留内部目录结构。跨目录链接可在[完整仓库](../../README.md)中阅读。

| 压缩包 | 解压后从哪里开始 |
| --- | --- |
| [交互演示](KB84-explorer-v1.0.0.zip) | 双击 `explorer/index.html`，不接硬件即可逐键查看接线与样板测试结果。修改数据或重新生成网页需要完整仓库。 |
| [嘉立创 EDA 工程](KB84-EDA-v1.0.0.zip) | 用专业版打开 `hardware/N32H473_KB84_PCB_V1_5/` 内的同名 `.eprj3` 文件。七页原理图 PDF 在 `docs/`。 |
| [投板及贴装](KB84-manufacturing-v1.5.zip) | 先读 `manufacturing/README.md`，按需取内层 Gerber ZIP、BOM 和 CPL。请勿将整个下载包当作 Gerber 上传。 |
| [固件、网页与实测报告](KB84-firmware-RevC.zip) | 在 `firmware/` 运行 `python check.py`，按该目录的说明打开工作台或测试台。 |
| [V1.5 参考数据与重放脚本](KB84-reproduce-v1.0.0.zip) | 解压后在包内的 `reproduce/` 运行 `python -X utf8 -B tools/check_inputs.py`。如要重放冻结版，另取 EDA 工程包。 |

[本目录 SHA-256](SHA256SUMS.txt) 覆盖五份分包。[GitHub Release](https://github.com/xiaotian-R/kb84-ai-eda/releases/tag/v1.0.0) 还提供完整快照、视频、单页演示、PDF、BIN，发布页的同名校验清单覆盖这十个附件。GitHub 自动生成的 Source code 压缩包不在清单中。

在完整仓库根目录运行 `python -X utf8 -B tools/verify_release.py`，可将五份 ZIP 中的每个文件与对应源码或设计文件逐字节比较。该命令只读取已保存的原生校验结果。
