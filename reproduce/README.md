# KB84 机械键盘 · 硬件复现

用 Codex 和嘉立创 EDA 专业版，从空工程重新设计一把采用 N32H473CEU7 的 84 键热插拔 RGB 键盘。输入包提供引脚连接、器件选型和布局坐标，AI 负责绘制七页原理图、完成四层 PCB 布线并导出制造文件。

## 在另一台电脑上开始

1. 在 Windows 上安装 Codex、[嘉立创 EDA 专业版](https://lceda.cn/page/download) 和 Python 3.10 或更高版本。确保能访问官方器件库和立创商城。
2. [下载仓库](https://github.com/xiaotian-R/kb84-ai-eda/archive/refs/heads/main.zip)并解压。只将 `reproduce` 文件夹复制到仓库以外的空目录。
3. 在 Codex 中打开复制后的 `reproduce` 文件夹，新建会话，发送下方整段任务消息。

## 首条任务消息

> 请阅读 `inputs/设计任务书.md` 和 `inputs/13项布板约束.md`，根据 `inputs/` 中的设计数据，从空工程完成 KB84 键盘的原理图和 PCB。通过 PowerShell 调用嘉立创 EDA 专业版后台 CLI/API，不操作桌面，不读取已有 KB84 工程或历史会话。新文件统一保存到 `work/`。
>
> 先运行 `python -X utf8 -B tools/check_inputs.py` 检查输入。按立创商城 C 编号核对库存和贴片可用量，使用原厂型号对应的官方符号和原封装。仅主控 U1 允许外采。
>
> 按逐脚连接表绘制七页原理图。页内用导线连接，仅跨页使用网络标签。核对原生网表后，按给定的板框、轴位和器件坐标完成四层 PCB 布局布线，检查 84 个按键和两路各 42 颗 RGB 灯的连接。
>
> 重铺铜并保存，关闭后重新打开工程。确认原理图和 PCB 的 DRC 报错均为零、飞线为零，核对实际铜面连通性。将可编辑工程打包为 ZIP，另行导出 Gerber、BOM 和贴装坐标文件。
