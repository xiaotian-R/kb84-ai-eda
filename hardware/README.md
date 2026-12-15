# KB84 V1.5 硬件工程

用嘉立创 EDA 专业版打开 [N32H473_KB84_PCB_V1_5.eprj3](N32H473_KB84_PCB_V1_5/N32H473_KB84_PCB_V1_5.eprj3)。下载时请保留[整个工程目录](N32H473_KB84_PCB_V1_5)，入口文件依赖相邻的 `sch/` 和 `pcb/`。建议在副本上保存修改，保留原始目录用于核对。

这是紧凑型 75% 配列的 84 键有线键盘。电气矩阵用 6 行、16 列和 22 个 GPIO 扫描 84 个有效键位。两路 RGB 数据各驱动 42 颗灯。板框为 316 × 140 mm，圆角半径为 3 mm，标准 1U 间距为 19.05 mm。

## 七页原理图怎么读

| 页名 | 查看重点 |
| --- | --- |
| [P01_USB_INTERFACE](N32H473_KB84_PCB_V1_5/sch/Keyboard/P01_USB_INTERFACE.esch2) | J1 双面 USB 数据触点、U2 静电保护、R204 与 R205。D+ 经 R204 接 PA12，D− 经 R205 接 PA11。 |
| [P02_POWER](N32H473_KB84_PCB_V1_5/sch/Keyboard/P02_POWER.esch2) | U3 限流后形成 `5V_SYS`。U4 给逻辑电路提供 `+3V3`，U5 单独控制 `5V_LED`。 |
| [P03_MCU](N32H473_KB84_PCB_V1_5/sch/Keyboard/P03_MCU.esch2) | U1 N32H473CEU7、X1 8 MHz 晶振、复位和启动。接口逐脚分配见 [U1 引脚表](../firmware/board/U1引脚分配.csv)。 |
| [P04_KEY_MATRIX](N32H473_KB84_PCB_V1_5/sch/Keyboard/P04_KEY_MATRIX.esch2) | SW1 至 SW84 每个热插拔座配一颗 1N4148W。按行列网络追踪回 U1。 |
| [P05_RGB_CONTROL](N32H473_KB84_PCB_V1_5/sch/Keyboard/P05_RGB_CONTROL.esch2) | PA7、PB15 送出两路数据，U6 进行电平转换。PB9 控制灯电源，PC6 控制低有效的输出使能。 |
| [P06_RGB_A](N32H473_KB84_PCB_V1_5/sch/Keyboard/P06_RGB_A.esch2) 与 [P07_RGB_B](N32H473_KB84_PCB_V1_5/sch/Keyboard/P07_RGB_B.esch2) | 每条灯链有 42 颗 XL-1515RGBC-2812B，逐颗配 100 nF 旁路电容。 |

J2 是六针 SWD，按引脚 1 至 6 依次为 `+3V3`、`SWDIO`、`GND`、`SWCLK`、`NRST`、`GND`。J3 的四针依次为 `GND`、`UART1_TX`、`UART1_RX`、`+3V3`。针号以原理图和板上 1 脚标记为准。烧录与调试步骤见[固件说明](../firmware/README.md)。

## 追踪一颗键

以左 Shift 为例。在 P04 找到 `SW61.1`，沿 `COL2` 到 U1 的 17 脚 PB0。`SW61.2` 和 `D61.2` 接在一起，`D61.1` 沿 `ROW4` 到 U1 的 12 脚 PA4。打开[全板逐脚连接表](../firmware/board/全板逐脚连接.csv)，可以同时看到设计中使用的 `KEY_061` 和 EDA 分配的原生网络名。

| 键帽 | 热插拔座 / 二极管 | 扫描位置 | 灯珠 / 旁路电容 | 链内索引，从 0 开始 |
| --- | --- | --- | --- | --- |
| Esc | SW1 / D1 | ROW0、COL0 | LED1 / C301 | A · 0 |
| 左 Shift | SW61 / D61 | ROW4、COL2 | LED61 / C361 | B · 18 |
| 右方向键 | SW84 / D84 | ROW5、COL15 | LED75 / C375 | B · 32 |

右方向键是一个容易查错的例子。键号是 84，对应灯号却是 75。改灯效或排查暗灯时，先用[键位与灯号映射](../manufacturing/键位与灯号映射.csv)查 `led_ref` 和 `rgb_chain_index`，再到对应的灯链页检查相邻器件。

## AI 与 EDA 各做了什么

AI 依据键位、矩阵及器件约束组织重复电路和坐标数据。工程保留了[布局数据](N32H473_KB84_PCB_V1_5/matrix_layout.json)、[设计网表](N32H473_KB84_PCB_V1_5/netlist.json)和[逐位 BOM](N32H473_KB84_PCB_V1_5/BOM.csv)，便于复核。EDA 保存的[四层 PCB](N32H473_KB84_PCB_V1_5/pcb/PCB1.epcb2)可逐层查看顶层元器件、L2 地平面、L3 灯电源平面与底层轴座。实铜检查把各个引脚与实际铜面对应起来，能发现只有网络名一致、铜却没接上的问题。

人工评审提出的 13 项意见促成了电源分支、晶振下方净空和扇出等调整。阅读[核验记录](../verification/README.md)可了解每一类检查的范围。要独立尝试 AI 设计，从[复现输入](../reproduce/)开始。已有工程改版后，应重新跑原理图和 PCB 检查、重铺铜并导出一套配套的[制造文件](../manufacturing/README.md)。

本公开副本已替换账户标识和历史机器路径。七张原理图与 PCB 文件均保持冻结版的原始字节，[公开副本清单](../verification/public-project.json)列出了每个文件的 SHA-256。
