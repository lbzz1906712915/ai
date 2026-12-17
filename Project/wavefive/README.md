# 五峰 ABR 算法

## 1. 项目定位

五峰是一套听觉脑干反应（Auditory Brainstem Response, ABR）的完整算法实现，覆盖刺激触发、前置滤波、扫描切分、伪迹剔除、叠加平均、统计检测、波形合并与自动判读全链路。

支持 Click ABR、Tone Burst ABR（频率特异）与 Chirp ABR；记录侧固定 4 通道（左、右、通道 3、通道 4），内部采样率 48000 Hz，声级单位为 dB nHL。

判读采用经典统计信号处理：贝叶斯加权平均、Hotelling T²、F 分布与 χ² 序贯边界；不依赖神经网络与训练数据。

## 2. 算法分层

| 环节 | 主要实现 | 说明 |
| --- | --- | --- |
| 预处理滤波 | `HighLowPassFilter`、`HighLowPassFirFilter`、`HighPassFilter`、`LowPassFilter` | 由 `MathNet.Filtering` 提供 IIR/FIR 基础 |
| 扫描切分 | `RecordHandler`、`BufferSplitter` | 连续采集流切成等长扫描 |
| 伪迹剔除 | `MergedRejection`、`RejectionSkip`、`SweepCounting` | 按幅度与扫程置拒绝标志，不传阈值 |
| 叠加平均 | `NormalAverage`、`GenericWeightedAverage`、`BayesianAverage`、`BayesianAverage2`、`ComplexFftAverage`、`FmpiAverage` | 时域、加权、贝叶斯与频域平均 |
| 时域检测 | `HotellingT2Algorithm`、`HotellingT2Statistics`、`CGSTValues`、`PValueCalculator` | 多变量 T² 与分组序贯检验 |
| 频域检测 | `FmpiDetector`、`FmpISingleChannelDetector`、`PValueCorrection`、`DofCalculator` | 频域多点 F 检测与质量评分 |
| 波形与潜伏期 | `MergeWaveforms`、`NarrowBandLatency`、`SingleEpTest`、`EpMeasurement` | 波形合并、潜伏期、测量流程 |
| 多频段 | `SingleMultiBandTest`、`MultiBandTestLogic`、`MultiBandMeasurement` | Chirp/多频段并行测量 |
| 调度 | `AnalyzerManager`、`FilterManager`、`AnalyzerData` | 分析器按固定顺序串联，环节间只传数据对象 |

数据流单向：**滤波 → 切分 → 剔除 → 平均 → 检测 → 合并 → 判读**。

数值依赖：`MathNet.Numerics 5.0`、`MathNet.Filtering 0.7`。

## 3. 文档

- `docs/report/*.md`：算法说明源文，共 12 章，按信号链逐环节展开。
- `docs/render_pdf.py`：源文渲染脚本。
- `docs/五峰-ABR-算法说明.pdf`：排版成品。

## 4. 技术路线

| 阶段 | 工作 | 产出 | 判据 |
| --- | --- | --- | --- |
| M1 | 算法设计与方法级说明 | 本套文档 | 关键环节 100% 覆盖 |
| M2 | 参考实现：C# / Python | 可运行实现 | 合成信号通过 |
| M3 | 数值验证：与标准统计量、解析解比对 | 误差报告 | 平均与检测逐点对齐 |
| M4 | 临床样本验证：真实 ABR 数据 | 一致性报告 | 波 V 潜伏期、幅值、判读一致率达标 |
| M5 | 交付：文档、实现、测试集、限制说明 | 项目交付包 | 可复现、可审计 |

## 5. 风险与边界

- **医疗器械法规**：用于临床判读需符合 NMPA/FDA/CE 及软件生命周期要求。
- **校准数据**：刺激声级与换能器灵敏度依赖校准文件与设备，算法层只消费已标定的 dB nHL。
- **阈值与参数**：幅度伪迹阈值由硬件控制层置位，算法层不感知具体数值。
- **多频段路径**：分频与并行激励在刺激生成侧完成，算法层按外部带通分解对接。
- **行为验证**：统计表、序贯边界等需以合成信号与真实样本双重校验。

## 6. 下一步

1. 确定目标场景与器械分类，明确软件生命周期要求。
2. 建立合成 ABR 测试集，先验证平均与检测，再验证完整流程。
3. 优先完成 `AveragingMethods`、`HotellingT2`、`Fmpi` 三块参考实现。
4. 采集真实样本做波 V 潜伏期与判读一致率评估。
