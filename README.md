# OceanView MCP 0.2.0

A local Windows [Model Context Protocol](https://modelcontextprotocol.io/) server for OceanView spectroscopy. Read cached spectra, export XY data and metadata, control the built-in simulator, and analyze optical measurements with 14 tools over stdio.

**Scope** — Tested with the OceanView 2.0.14 Win64 simulator. Physical instruments have not been validated. Acquisition control, setting changes and shutter actuation are restricted to one simulated device with one acquisition node. This independent project does not include OceanView, its drivers or a JDK.

[中文使用指南与全部工具](USAGE.zh-CN.md) · [Download ZIP](https://github.com/zychen427/oceanview-mcp/archive/refs/heads/main.zip)

## Quick start / 快速安装

Use 64-bit Windows, Python 3.14, a full JDK 21 with the Attach API and an existing OceanView installation. Extract the source into a writable directory. In PowerShell, open that directory and replace the example paths below. OV_HOME must be the directory containing _jvm/bin/javaw.exe. The compiler JDK is separate from OceanView's bundled Java runtime.

在源码目录中运行以下命令。将示例路径替换为本机实际路径。OV_HOME 指向包含 _jvm 文件夹的目录。无需替换 OceanView 自带的 Java。

```powershell
$env:OV_JDK = 'C:\Tools\jdk-21'
$env:OV_HOME = 'C:\Program Files\OceanView\oceanview'
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe build.py
.\.venv\Scripts\python.exe -m unittest discover -s tests
```

Open one OceanView instance in the same Windows user session and start a simulated acquisition. Run a read-only connection test. The intentional out-of-range argument check can print a rejected-arguments log line.

打开一个 OceanView 模拟采集项目后执行只读连接测试。测试会主动提交一次超范围参数以检查拦截逻辑。

```powershell
.\.venv\Scripts\python.exe -X utf8 verify.py
```

## Connect to Codex / 接入 Codex

Copy [the example](codex.example.toml) into the appropriate Codex configuration, adjusting the four paths. Keep any existing settings and avoid duplicate server sections. Reload the MCP client and call `oceanview_status` to discover the acquisition ID.

将配置示例合并到项目的 `.codex/config.toml` 或用户配置中，修改四处路径，重新加载服务。先查询设备和采集编号。示例请求如下。

- Read the current spectrum and report the strongest peak and the integration time.
- 查询 450、550、650 nm 的强度，并计算 500–600 nm 的积分。
- 每隔 10 秒保存一帧，共 30 帧，记录 580 nm 的变化。

## Data and timing

- Exports go to `exports/` in this checkout. Keep CSV and JSON files together. They may contain local paths, measurement metadata and sample labels. The repository ignores exports and build outputs.
- Use the actual frame timestamps for time-series analysis. The server samples the latest cached frame at each interval and skips intervening frames. Keep the MCP session alive. Timing is best effort.
- Transmittance is calculated as (sample − dark) / (reference − dark). Absorbance is the negative base-10 logarithm of that ratio. The server flags invalid points and checks that the input records are compatible.
- Use only trusted code. The bridge loads a Java agent into the matching application with the [JDK Attach API](https://docs.oracle.com/en/java/javase/21/docs/api/jdk.attach/com/sun/tools/attach/VirtualMachine.html). It uses internal OceanView classes that may change between versions. Each request detaches its client, though loaded classes may remain until OceanView exits. Avoid high-frequency polling. No network listener is required.

## Verification

The 44 offline tests use synthetic data. Two optional integration checks **change simulator settings and write sample files**. Run them only on a disposable simulator project. The second requires a single running simulator at 100 ms, one scan, boxcar 0 and shutter open. Both attempt to restore original settings. Check the application after any interrupted run.

```powershell
.\.venv\Scripts\python.exe -X utf8 verify.py --exercise-simulator
.\.venv\Scripts\python.exe -X utf8 verify_features.py
```
