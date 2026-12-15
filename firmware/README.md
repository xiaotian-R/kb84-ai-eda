# KB84 · 84 键可编程机械键盘

**N32H473CEU7 · PCB V1.5 · 固件 RevC · 2026-12-14**

本包包含可独立构建的裸机 C 固件、已验证的 Flash 镜像、两个离线网页工具、板级连接表与样板测试记录。支持 6 × 16 矩阵扫描、USB HID 键盘、基础层和 Fn 层、8 组宏、84 键独立 RGB、断电保存与逐键隔离测试。

## 从这里开始

| 你要做的事 | 入口 |
| --- | --- |
| 已有 RevC 键盘，修改键位、宏、灯效 | 用桌面 Chrome 或 Edge 打开 [键盘工作台](kb84/gui/KB84.html)，先导出当前配置。可离线导入 [默认配置](profiles/default.json)。 |
| 逐个测试实体开关 | 单独打开 [按键测试台](kb84/gui/KB84-Tester.html)，连接后等到显示「已隔离」再按键。全部松开后导出报告并结束测试。 |
| 给相同版本的新板烧录 | 先确认 [J2 接线与板号](docs/HARDWARE.md)，再按 [烧录指南](docs/FLASH.md) 使用 [RevC 固件](prebuilt/KB84_flash.bin)。已有镜像，无需先编译。 |
| 查看样板结果 | [实板记录与测试边界](kb84/verification/README.md) 包含 84/84 个物理键位的 [原始 CSV](kb84/verification/KB84_按键测试_20261214161932.csv)。 |
| 修改代码或接入自己的上位机 | 先看下方构建步骤，再查 [固件说明](kb84/README.md)、[配置协议](docs/PROTOCOL.md) 和 [网页使用说明](kb84/gui/README.md)。 |

**请完整解压后使用。** 下文命令均在本文件所在目录执行。PCB V1.5 为本固件的适配基准。其他键盘即便使用相同主控，也要重新核对 GPIO、供电、晶振与灯链。

## 校验与构建

仅检查交付文件、历史记录、矩阵及模拟烧录逻辑，安装 Python 3.10 或更高版本即可。此命令不联网，也不连接设备。

```powershell
python check.py
```

编译完整键盘固件需要 Arm GNU Toolchain，确保 `arm-none-eabi-gcc`、`arm-none-eabi-objcopy` 和 `arm-none-eabi-size` 在 PATH 中。工程自带启动代码和链接脚本，不依赖厂商 SDK。以下命令构建并与 RevC 比较。

```powershell
python build.py --verify
```

修改源代码后运行 `python build.py` 即可。Windows 也可直接运行 `.\kb84\build.ps1`。程序生成到 `kb84/build/`，保留原版 `prebuilt/`。不同编译器或源码会改变二进制，`--verify` 要求字节完全一致。

| 文件 | 适用场景 |
| --- | --- |
| `KB84_flash.bin` | 裸镜像，起始地址 `0x08000000`。RevC 长度 8,080 字节。 |
| `KB84_flash.hex` | Intel HEX，包含地址信息。 |
| `KB84_flash.elf` | 带符号的可执行文件。随包版移除了调试路径，重新构建可取得完整调试信息及 MAP 文件。 |
| `KB84_ram.*` | 重新构建时生成，仅供 RAM 调试，禁止当作 Flash 固件写入。 |

## 开发自测

完整离线测试还需要 Node.js 20 或更高版本及 LLVM（含 Clang、LLD、wasm-ld）。Windows 需要 lld-link。以下命令会检查文件清单、重建原版、核对三种固件格式、验证按键与 USB 逻辑，并用 C 实现和模拟设备测试网页交互。它不会打开调试器或连接 USB 设备。

```powershell
python check.py --all
```

本版验证环境为 Windows x64、Python 3.12.10、Arm GNU 15.2.Rel1（GCC 15.2.1）、Clang 22.1.1 和 Node.js 24.19.0。清单用于检查**未改动的发布包**。二次开发时可单独运行 [分项测试](kb84/README.md)。要重建 `layout.h`，请先备份改动，再运行 `python kb84/tests/layout.py`。带 `--check` 只核对，不写文件。

## 源码导航

| 模块 | 文件 |
| --- | --- |
| 启动、向量表、时钟、主循环和内存分区 | [main.c](kb84/main.c) · [clock.c](kb84/clock.c) · [kb.ld](kb84/kb.ld) · [kb.h](kb84/kb.h) |
| 物理扫描、去抖、Fn、宏、HID 键值 | [scan.c](kb84/scan.c) · [keys.c](kb84/keys.c) · [layout.h](kb84/layout.h) |
| USB 描述符、键盘报告、配置协议与双页存储 | [usb.c](kb84/usb.c) · [config.c](kb84/config.c) · [store.c](kb84/store.c) |
| 两路 SPI / DMA 灯效 | [lights.c](kb84/lights.c) · [独立单灯调试示例](led1/README.md) |
| 板级数据 | [主控引脚](board/U1引脚分配.csv) · [键位与灯序](board/84键_坐标矩阵灯链.csv) · [逐脚连接](board/全板逐脚连接.csv) |

## 使用边界

- 键盘通过 Type-C 数据线连接。网页改键和测试无需 J-Link。若本地文件不能使用 WebHID，可按 [网页说明](kb84/gui/README.md) 启动本地服务。
- 样机 USB 使用非独占测试编号 `1209:0001` 和固定序列号 `KB84-CE-01`。产品化前请配置适用的 VID/PID 和每台设备唯一的序列号，同步更新 `usb.c`、两个网页及测试程序。
- 包内带源代码、板级数据和软件验证记录。可编辑 EDA 工程、制板文件、编译器、SEGGER 驱动与国民技术二进制算法由各自的工程或工具渠道提供。烧录指南附带算法导入方法。
- KB84 自有软件按 [MIT](LICENSE) 许可，图文按 [CC BY 4.0](LICENSE-docs.txt) 许可，board 下的硬件设计数据按 [CERN-OHL-P-2.0](LICENSE-hardware.txt) 许可。署名为 KB84 contributors。第三方工具依其各自条款使用。

文件校验清单见 [SHA256SUMS.txt](SHA256SUMS.txt)。完整发布包的摘要见发布目录下的 SHA256SUMS.txt。
