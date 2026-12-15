# OceanView MCP 使用指南

| 工具 | 参数 | 结果 |
|---|---|---|
| oceanview_status | 无 | 进程、驱动、模拟标志、节点 source_id、采集状态、数据类 |
| oceanview_spectrum | source_id，offset 默认 0，limit 默认 0，上限 256 | 最新缓存帧的摘要、元数据、时间、XY 哈希和可选的局部点对 |
| oceanview_export | source_id | 在 exports 内新建完整 CSV 和同名 JSON，返回两条路径与哈希 |
| oceanview_control | source_id，action 取 pause、step 或 play | 只允许一个模拟设备且只有一个采集节点，返回操作后状态。单步前必须暂停 |
| oceanview_settings | source_id | 读取模拟器控件当前值，包括暂停时尚未应用到新帧的设置 |
| oceanview_configure | source_id，可选 integration_ms、scans、boxcar、shutter_open | 模拟器设置及读回。连续运行时还会检查新帧 |
| oceanview_capture | source_id、role、可选 label 和 optical_path_ready | 分别保存 dark 暗谱、reference 空白参考谱或 sample 样品谱 |
| oceanview_records | role、limit | 按时间列出原始记录及 record_id，默认 20 条 |
| oceanview_optics | sample_id、dark_id、reference_id、可选 min_reference_counts 和 wavelengths_nm | 离线导出净信号、透过率、吸光度、质量标记，返回指定波长的结果 |
| oceanview_analyze | source_id 或 record_id，可选 wavelengths_nm、bands_nm、top_peaks、min_prominence、full_scale_counts | 取点、波段积分和平均、局部寻峰、半突出度宽度、满量程检查 |
| oceanview_average | record_ids | 对 2–50 条不同时间的同类记录逐点计算均值、样本标准差和 RSD |
| oceanview_series_start | source_id、count、interval_s，可选 wavelengths_nm、label | 定时保存每帧及指定波长的时间序列，返回 job_id |
| oceanview_series_status | 无 | 查询本服务最近一组定时采样的状态、偏差和文件 |
| oceanview_series_stop | job_id | 取消后续保存，保留已采集文件，不暂停软件 |

## 常用操作和数据处理

- **调参**。例如“把模拟器调为 80 ms、平均 2 次、Boxcar 1，确认新帧生效”。工具接受整数毫秒 1–10000、平均次数 1–100、Boxcar 0–50，积分时间乘以平均次数最多 10 秒。这是本版工具的限制。暂停时设置只核对控件值，需单步或恢复后再取新帧。
- **暗谱与空白**。模拟器连续采集时，保存 dark 会临时关闭模拟快门，并在结束时恢复初始位置。reference 使用当前光路，样品与参考的光路条件由操作者确定。对实物的暗谱与参考谱，只在已遮光或准备好空白并明确确认后才应传入 optical_path_ready=true。MCP 自行保存文件，不覆盖 OceanView 项目里的校准。默认导出标记为 sample。
- **透过率和吸光度**。按 record_id 选取同一会话的三条不同时间记录，校验文件哈希、设备、节点、波长、单位、积分时间、扫描平均和 Boxcar。设样品、暗谱和参考值为 S、D、R。净信号为 S−D，T=(S−D)/(R−D)，输出 100T 和 A=−log₁₀T。R−D 不高于阈值时两列留空，默认阈值为 0 counts，可按噪声另设。T≤0 时仅吸光度留空。T>1 保留并标记。指定波长先线性插值三条原始曲线再计算。常见的散射、杂散光和漂移未校正，仪器光路、样品和空白是否匹配也无法仅靠元数据确认。
- **光谱分析**。例如“读取 450、550、650 nm，计算 500–600 nm 积分，按突出度给出前 5 个峰”。波长须严格递增，禁止外推。按实际波长间距梯形积分，面积单位为原信号单位乘 nm，波段平均等于面积除以区间长度。[SciPy find_peaks](https://docs.scipy.org/doc/scipy/reference/generated/scipy.signal.find_peaks.html) 按峰突出度排序，[峰宽](https://docs.scipy.org/doc/scipy/reference/generated/scipy.signal.peak_widths.html) 在峰高减去一半突出度处计算，换算到 nm。输入已知的满量程计数才报告达到或超过该值的点数。默认不平滑。重复谱 RSD 采用 100×样本标准差/绝对均值，均值为零时留空。
- **定时记录**。例如“每 10 秒保存一次，共 30 帧，同时跟踪 580 nm”。支持 2–1000 帧，间隔 2–3600 秒，须长于单次总积分时间。依赖正在运行的 MCP 进程，每进程一次只能运行一组。保持会话和 OceanView 连续采集，避免从其他会话改参。每次读取最新缓存帧，会跳过两次读取之间的其他帧。出现重复时间戳、主要设置变化或错过下一次计划时停止并保留数据。时间分析使用 frame_ms 或 frame_elapsed_s，timing_error_s 为相对第一帧的实际经过时间减去计划经过时间。此功能适合秒级记录，无法保证硬件触发精度。

CSV 的 x、y 单位按 JSON 的 x_axis、y_axis 读取。JSON 同时保留软件返回的采集参数与原始字符串，timestamp_ms 为软件帧时间，retrieved_utc 为读取时间。peak_x 取全局最高值首次出现的位置，未做平滑、拟合和基线校正。模拟文件名以 SIMULATED 开头，未确认来源标为 UNVERIFIED。simulated=false 仅表示未能确认所有已打开设备都是模拟设备。

连续采集时每次调用可能对应不同帧。跨调用拼接须同时核对时间和哈希。导出在一次调用中抓取两个坐标数组，避免分片跨帧。当前实现读取采集节点的 SpectrumData，不涵盖图中任意派生曲线。应按需调用，避免高频轮询。每次请求会启动一个短时 Java 客户端，反复加载 Java agent 可能增加 JVM 资源占用。
