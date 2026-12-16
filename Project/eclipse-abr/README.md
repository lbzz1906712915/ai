# Eclipse ABR 算法提取项目

## 1. 立项结论

**建议立项，技术路径可行；但按“合规分析 + 独立复现”推进，不直接把反编译代码用于产品。**

已确认安装包是 Interacoustics Eclipse EP 4.7.1（Demant 系）的 Windows 安装程序。核心诱发电位处理位于 .NET 程序集 `Demant.PlatformInternal.EpCore.dll`（程序集版本 1.1.1.0，229 个类型、859 个方法、54.6 KB IL）。类型名和方法名未混淆，841 个方法带完整 IL，贝叶斯平均、Hotelling T² 检测、FMPI 检测、滤波、伪迹剔除、波形合并等均可静态读取。

## 2. 输入资产

| 项 | 值 |
| --- | --- |
| 原始包 | `Eclipse-ep-4-7-1.zip`，781 MB |
| 安装载荷 | `EPxx 4.xx.msi`，437 MB |
| 内嵌 CAB | 453 个文件，解包后 564 MB |
| PE 文件 | 194 个，其中 .NET 54 个、原生 139 个 |
| 核心程序集 | `Demant.PlatformInternal.EpCore.dll`，166,912 字节 |

工作区：

- `source/`：MSI（已加入 `.gitignore`）
- `extracted/msi_stream/`：MSI 内嵌 CAB
- `extracted/cab/`：CAB 解包文件
- `analysis/named/`：关键程序集的语义化软链接
- `analysis/`：清点脚本与报告
- `docs/`：算法说明（`report/*.md` 源文、`render_pdf.py` 渲染脚本、`Eclipse-EP-ABR-算法说明.pdf` 成品）

## 3. 算法地图

| 环节 | 类型/方法 | 说明 |
| --- | --- | --- |
| 预处理滤波 | `HighLowPassFilter`、`HighLowPassFirFilter`、`HighPassFilter`、`LowPassFilter` | 基于 MathNet.Filtering |
| 平均 | `NormalAverage`、`GenericWeightedAverage`、`BayesianAverage`、`BayesianAverage2`、`ComplexFftAverage`、`FmpiAverage` | 含加权、贝叶斯、频域平均 |
| 伪迹剔除 | `MergedRejection`、`RejectionSkip`、`SweepCounting` | 按幅度/扫程剔除 |
| 统计检测 | `HotellingT2Algorithm`、`HotellingT2Statistics`、`PValueCalculator`、`TestCorrectedAlphaCalculator` | ABR 自动判读核心 |
| FMPI 检测 | `FmpiDetector`、`FmpISingleChannelDetector`、`PValueCorrection` | 频域多点多指标检测 |
| 波形处理 | `MergeWaveforms`、`NarrowBandLatency`、`SingleEpTest`、`EpMeasurement` | 波形合并、潜伏期、测量流程 |
| 多频段 | `MultiBandMeasurement`、`MultiBandTestLogic`、`SingleMultiBandTest` | 多频段/多通道 |
| 原生组件 | `IAveraging`、`IAveragingEx`、`IMathERACpp` | 旧 COM 平均器、Aided Cortical 检测 |

依赖：`MathNet.Numerics 5.0`、`MathNet.Filtering 0.7`、`Demant.PlatformInternal.Tools`、`Demant.Interface.Hardware`、`Ia.MessageBus`。

## 4. 技术路线

| 阶段 | 工作 | 产出 | 判据 |
| --- | --- | --- | --- |
| M0 | 确认授权、用途、合规边界 | 合规结论 | 明确可用于哪些场景 |
| M1 | 静态还原：IL → C# 伪代码 | 方法级算法说明 | 关键类 100% 覆盖 |
| M2 | 行为验证：隔离 Windows VM 安装，构造合成信号，采集中间数据 | 输入/输出样本 | 与静态实现对齐 |
| M3 | 独立复现：C#/Python clean-room 实现，不引用原程序集 | 参考实现 | 合成信号通过 |
| M4 | 金标准对比：真实 ABR 样本与 Eclipse 输出对比 | 误差报告 | 波 V 潜伏期/幅值/判读一致率达标 |
| M5 | 交付：算法文档、参考实现、测试集、限制说明 | 项目交付包 | 可复现、可审计 |

## 5. 风险与边界

- **知识产权**：安装包含 Interacoustics/Demant 版权与许可限制，直接复制代码可能侵权。
- **医疗器械法规**：用于临床判读需符合 NMPA/FDA/CE 及软件生命周期要求。
- **参数与训练数据**：部分阈值、范数、预计算表可能依赖厂商数据，需通过行为测试反推。
- **原生代码**：`IMathERACpp` 等为 C++，静态分析成本高于 .NET 部分。
- **只读反编译的准确性**：IL 可读不等于语义完全等价，必须做行为验证。

## 6. 下一步

1. 确认本项目是科研/互操作/自研替代中的哪一种，以及是否获得厂商授权。
2. 在隔离 Windows VM 安装 Eclipse，采集一组已知输入与输出。
3. 优先还原 `EpCore` 的 `AveragingMethods`、`Algorithms.HotellingT2`、`Algorithms.Fmpi`。
4. 建立合成 ABR 测试集，先验证平均与检测，再验证完整流程。
