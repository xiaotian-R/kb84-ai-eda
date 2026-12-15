# KB84 RevC · J-Link 烧录与回读

以下步骤适用于 **N32H473CEU7 / KB84 PCB V1.5**。调试目标名为 `N32H473CE`，内部 Flash 容量 512 KiB，接口为 SWD，脚本使用 1000 kHz。参考环境为 Windows x64、J-Link V7.82b、Python 3.12 x64。所有命令在解压后的包根目录运行。

## 1. 准备目标板

1. 已能连接工作台的键盘，先导出当前配置 JSON，再关闭工作台与测试页。准备烧录时松开按键。
2. 断电后按 [J2 对照表](HARDWARE.md) 接线。从 U1 所在面看，Type-C 朝上，J2 左侧方焊盘起依次是 VTref、SWDIO、GND、SWCLK、NRST、GND。
3. USB 数据线接 J1 供电，VTref 只用于检测 3.3 V。不要从 J-Link 再向板子送电。确认板号、U1 丝印和方向。脚本检查的是内核 ID，无法据此区分所有同内核主控。
4. 如果这是一块运行未知程序的板子，先用适用的调试工具另做整片备份。下面的脚本只备份首个 8 KiB 页。

## 2. 准备驱动与算法

安装 [SEGGER J-Link 软件及驱动](https://www.segger.com/downloads/jlink/)，确认有 `JLink_x64.dll`。建议在独立 Python 环境中安装硬件脚本依赖。仅网页操作不需要这些工具。

```powershell
python -m pip install -r tools/requirements-hardware.txt
python tools/prepare_jlink.py --download
python tools/prepare_jlink.py --check
```

`--download` 获取 [国民技术 J-Link 补丁 V1.8.0](https://www.nsing.com.sg/uploads/Microcontrollers/Common_Platform/Soft_Development_Platform/JLink_tool_adds_Nations_chip_V1.8.0.zip)，校验原包并提取其中 `JLinkV7.7 and above/Devices/Nationstech/N32H47x_512.FLM`。只在包内 `tools/jlink` 放置该算法，使用随附的 [设备定义](../tools/jlink/JLinkDevices.xml)。不覆盖已安装的 J-Link 设备库。

若电脑离线，提前取得原始补丁 ZIP，放到包根目录，使用以下命令替代 `--download`。也可传入从该目录取出的原始 FLM 文件路径。

```powershell
python tools/prepare_jlink.py --from-file .\JLink_tool_adds_Nations_chip_V1.8.0.zip
python tools/prepare_jlink.py --check
```

| 校验对象 | SHA-256 |
| --- | --- |
| 补丁 ZIP | `684a786fc2e5daa3d8a78af1f84c0edae14f29bfc22538d898ba9db9b43af060` |
| N32H47x_512.FLM | `c6a0e22e1a8d8f3c9448e9eec0deace027cb4e9f94ec7e9dece422c3d11306c9` |
| RevC BIN | `0aa471047550e15664393ecfd2db80d879eb38784388101ee16740c97983bbb3` |

若厂商更新下载文件导致校验失败，请获取上述版本。其他软件包中的同名算法可能内容不同。`--check` 仅检查本地算法文件，未验证探针和目标板。

## 3. 先读取，再选择一个镜像

```powershell
python kb84/probe.py
```

默认只连接并读取诊断，不写程序。仅连接一个探针时可省略序列号。多个探针或需要写入时请使用 `--serial` 选择实际探针。若 DLL 不在默认路径，给每条 `probe.py` 命令追加 `--dll "实际安装目录\JLink_x64.dll"`。连接阶段会在系统临时目录建立本次所需的独立设备库。

已运行完整固件时，正常可看到 `magic=0x4b423834`、`stage=4`。连接数据口并完成 USB 枚举时 `config=1`。空白板没有有效的运行状态，请先核对目标板电压和型号。

**使用随包 RevC 原版**，可直接执行以下 PowerShell 命令，按提示输入实际 J-Link 序列号。

```powershell
$sn = Read-Host 'J-Link serial number'
python kb84/probe.py --serial $sn --flash --release
```

**使用自己编译的程序**，先构建成功，再执行下列命令。此时读取 `kb84/build/KB84_flash.bin`。

```powershell
python build.py
if ($LASTEXITCODE -ne 0) { throw 'Build failed' }
$sn = Read-Host 'J-Link serial number'
python kb84/probe.py --serial $sn --flash
```

## 4. 处理旧镜像并验证

- 首次写入前脚本暂停并读取首个 8 KiB 页两次，备份到 `kb84/backups/<原页SHA256>.bin`。空白页直接写入，已匹配时显示 `Image already installed`。
- 当旧页非空且与目标不同，脚本会打印 `Current page SHA256` 并停止。确认备份和目标板后，才可把此次读到的 **64 位十六进制旧页摘要** 传给 `--replace-page`。该摘要取自当前板上旧程序所在的整页，不要填写上表中的 BIN 摘要。
- 下例继续使用随包 RevC。若要替换为自己编译的程序，请移除 `--release`。保留上一步的 `$sn`。

```powershell
$old = Read-Host 'Current page SHA256'
python kb84/probe.py --serial $sn --flash --release --replace-page $old
```

写入后检查 `Flash verified 8080` 及 RevC 摘要，重新读取 `stage` 和 `config`。用 USB 数据线直连电脑并打开 [工作台](../kb84/gui/KB84.html) 读取配置，再用 [测试台](../kb84/gui/KB84-Tester.html) 检查实体按键。需要隔离时等网页明确显示「已隔离」后再开始按键。`probe.py --matrix-test` 只进行 SWD 采样，不能隔离普通按键。

## 5. 二次开发注意事项

`probe.py` 只支持起始地址 `0x08000000`、长度为 8 字节整倍数且不超过 8,192 字节的程序。RevC 剩余 112 字节。链接脚本的程序区上限为 32 KiB，超出单页后需配套支持多页的备份、擦写和回读方法。不要直接移除长度检查。配置位于 `0x0807C000` 和 `0x0807E000` 两页，全片擦除会清除用户配置。

`led1/` 是早期点灯验证程序，写入后会替换键盘功能。恢复完整键盘请选择 `prebuilt/KB84_flash.bin`。
