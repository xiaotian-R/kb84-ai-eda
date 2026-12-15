# KB84 · 用 AI 和嘉立创 EDA 做一把机械键盘

[![KB84 发布短片概念封面](media/cover.jpg)](https://github.com/xiaotian-R/kb84-ai-eda/releases/download/v1.0.0/KB84-keynote-720p.mp4)

**[用 AI 从零设计](reproduce/README.md)　·　[在线拆解 84 颗键](https://xiaotian-r.github.io/kb84-ai-eda/)　·　[60 秒短片](https://github.com/xiaotian-R/kb84-ai-eda/releases/download/v1.0.0/KB84-keynote-720p.mp4)　·　[七页原理图](docs/KB84-v1.5.pdf)　·　[完整下载](https://github.com/xiaotian-R/kb84-ai-eda/releases/tag/v1.0.0)**

KB84 是一把紧凑型 75% 有线键盘。84 个热插拔键位，每键一颗 RGB 灯，配套裸机 C 固件和浏览器改键工具。**一块 V1.5 样板上的 84 个键都通过了按下和释放测试。** [查看原始 CSV](firmware/kb84/verification/KB84_按键测试_20261214161932.csv)

这个项目记录了 AI 怎么参与一块真实电路板的开发。人提出需求、审图、测量和逐键按压。AI 组织电路与布局数据、调用嘉立创 EDA、编写固件和测试工具。每一步都留有可以拿来对照的文件，从引脚表一直到测试报告。

## 让 AI 从空工程开始设计

[下载独立复现包](https://raw.githubusercontent.com/xiaotian-R/kb84-ai-eda/main/releases/KB84-from-scratch.zip) · [三步开始新会话](reproduce/README.md)

复现包包含快速开始、需求与设计规范、实现步骤和通用工具。人指定主控、MX 热插拔座和 RGB 灯珠，AI 自主决定其余选型、电路、引脚、分页、板框、层数和走线。请在仓库外的空目录开始，保存新设计和检验结果后再与下方样板对照。

## 先点一下右方向键

打开[交互演示](https://xiaotian-r.github.io/kb84-ai-eda/)，选择右下角的 **→**，试着切换三个视图。无需登录，也无需插入键盘。

| 视图 | 这颗键能告诉你什么 |
| --- | --- |
| 矩阵连线 | U1 的 PC11 接 COL15，经 SW84 和 D84 到 ROW5，回到 PA5。 |
| RGB 灯链 | 同一个位置的灯珠是 **LED75**，排在 B 链第 33 颗。直接用开关编号控制灯光会点错位置。 |
| 按键实测 | SW84 完成了两次按放。其余 83 个位置各一次，报告合计 85 次。 |

[![交互演示，选取一个键，追踪对应的矩阵、灯链和实板报告](explorer/preview.png)](https://xiaotian-r.github.io/kb84-ai-eda/)

也可以[下载单文件演示](https://github.com/xiaotian-R/kb84-ai-eda/releases/download/v1.0.0/KB84-explorer.html)离线查看。这个页面读取归档数据。手边有实物时，请用[逐键测试台](firmware/kb84/gui/README.md)。

## 选一个起点

| 想做什么 | 阅读 | 下载 |
| --- | --- | --- |
| 让 AI 从空工程自主设计 | [产品需求及首条任务消息](reproduce/README.md) | [独立复现包](https://raw.githubusercontent.com/xiaotian-R/kb84-ai-eda/main/releases/KB84-from-scratch.zip) |
| 查看已制板的 V1.5 | [开发过程](docs/process.md) · [基于原设计的复建与重放](replay-v1.5/README.md) | [V1.5 参考数据与检查脚本](releases/v1.0.0/KB84-reproduce-v1.0.0.zip) |
| 修改原理图或走线 | [七页图纸导览](hardware/README.md) · [13 项改版记录](verification/13项PCB改版验证.md) | [嘉立创 EDA 专业版工程](releases/v1.0.0/KB84-EDA-v1.0.0.zip) |
| 制板和贴装 | [生产文件怎么选](manufacturing/README.md) · [键位与灯号映射](manufacturing/键位与灯号映射.csv) | [Gerber、BOM、CPL](releases/v1.0.0/KB84-manufacturing-v1.5.zip) |
| 烧录、改键、写宏、调灯和逐键测试 | [固件快速开始](firmware/README.md) · [J2 接线](firmware/docs/HARDWARE.md) · [WebHID 协议](firmware/docs/PROTOCOL.md) | [RevC 源码、镜像和网页](releases/v1.0.0/KB84-firmware-RevC.zip) |
| 研究交互演示的数据来源 | [页面生成和测试](explorer/README.md) | [演示源码](releases/v1.0.0/KB84-explorer-v1.0.0.zip) |

### 板级设计与 PCB

| 项目 | V1.5 设计 |
| --- | --- |
| 主控与连接 | N32H473CEU7，USB Type-C，J2 保留 SWD，J3 引出串口 |
| 机械 | 316 × 140 mm 四层板，1U 间距 19.05 mm，底面 CPG151101S11-16 热插拔座 |
| 扫描 | 6 行 × 16 列，22 个 GPIO，84 个有效位置，每键独立二极管 |
| 灯光 | 2 × 42 颗 XL-1515RGBC-2812B，数据串接，电源并联 |
| 固件 | USB HID、基础层与 Fn 层、8 组宏、独立灯光、掉电保存、隔离测试 |

[主控页](docs/mcu.png) · [矩阵页](docs/matrix.png) · [PCB 预览](docs/pcb-layout.png) · [U1 引脚分配](firmware/board/U1引脚分配.csv) · [全板逐脚连接](firmware/board/全板逐脚连接.csv)

**复投前请注意**，U1 按客供处理，库存是 2026 年 12 月 1 日的快照。J1 含固定脚，请和工厂确认贴装方式。轴体、键帽、定位板、卫星轴和外壳另备。封面是概念渲染，下面是样板实拍。

[![样板通电后的彩虹灯光，点击打开实拍短片](media/lighting.gif)](media/prototype.mp4)

### 从第一颗灯到 84 键验收

第一颗灯亮起后，USB 通信和矩阵扫描还得分别验证。联调时用 SWD 观察固件状态，再通过网页向键盘发送隔离命令。测试中的 KB84 继续扫描矩阵，普通键盘接口只报告松键状态，避免把快捷键发给电脑。测试结束后松开所有键并退出隔离。

[![KB84 按键测试台操作界面](firmware/kb84/verification/KB84-Tester.png)](firmware/kb84/verification/README.md)

- **设计检查**　[公开工程回读](docs/native-check.json)记录 7 页原理图、393 个器件、222 个网络。原理图 DRC、PCB DRC 和飞线均为 0。[历史重铺检查](verification/README.md)另行核对了实际铜面及制造数据。
- **实物检查**　[烧录回读和按键记录](firmware/kb84/verification/README.md)来自 2026 年 12 月 14 日的一块样板。84/84 只覆盖物理键的按下与释放。整板功耗、灯珠色差、长期 USB 稳定性等仍需专门测试。
- **设备标识**　RevC 使用测试 VID/PID 和固定样机序列号。对外分发设备前应准备合适的 USB 标识并同步修改固件和网页。[固件说明](firmware/README.md)

## 在本地验证这次发布

在完整仓库根目录运行。第一条需要 Python 3.10 或更高版本，第二条使用 Node.js 24。两者均可离线运行，不访问硬件。

~~~sh
python -X utf8 -B tools/verify_release.py
node explorer/test.mjs
~~~

前者检查独立复现包、14 个公开工程文件、键位与灯链、历史回读和五份下载包。后者依次点选 84 键并核对三种视图。安装[完整工具链](firmware/README.md)后可运行 `python -B firmware/check.py --all` 重新编译并比对三种镜像。

[历史验证记录](verification/README.md)适用于 V1.5 样板和配套 RevC 固件。新的自主设计尚未完成端到端验证，接线或灯序改变后需适配固件并重新实测。

## 参与项目

欢迎提交[复现记录、硬件实测与改进](CONTRIBUTING.md)。项目组织参考了同一作者的 [FOC840](https://github.com/xiaotian-R/foc840-jlc-eda)。

自有软件采用 MIT，电路、PCB 及制造设计采用 CERN-OHL-P-2.0，原创图文和演示采用 CC BY 4.0。第三方器件库和商标等保留原条款。详见[授权范围及原文](LICENSE.md)。
