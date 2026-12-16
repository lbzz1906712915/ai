# 第 8 章 Hotelling T² 序贯检测

## 8.1 为什么用时域多变量检验

ABR 判读的本质问题不是"有没有波形"，而是"在某段潜伏期窗口内的波形起伏，是否显著大于噪声起伏"。单点幅值判据有两个致命缺陷：它只看一个时刻，且对噪声分布形状敏感。

Hotelling T² 给出的解决方案是：把分析窗内的波形表示成一个多维向量，检验这个向量的均值是否显著偏离零（在协方差意义下）。它是单变量 t 检验的多维推广，且自动考虑各点之间与各点之间的相关性——ABR 波形是平滑的，相邻采样点高度相关，忽略相关性会严重高估显著性。

`HotellingT2Algorithm` 是整个判读流程的核心，本节逐层拆解。

## 8.2 特征提取

### 参数

| 参数 | 默认值 | 含义 |
| --- | --- | --- |
| `NumberOfExtractedFeatures` | 25 | 特征维数 |
| `NumberOfPointsToAnalyze` | 75 | 分析窗内的采样点数 |
| `FirstIndexToAnalyze` | 0 | 分析窗起点索引 |
| `NumberOfEpochForEachStatisticalTest` | 200 | 每次统计检验用的扫描数 |
| `MaxNumberOfEpochs` | 4000 | 单次测量的扫描上限 |
| `NumberOfCgstStages` | 10 | 序贯检验的阶段数 |
| `AlphaValue` | 0.05 | 显著性水平 |
| `Bootstrap` | `FrequencyDomain` | 零分布估计方式 |
| `NumberOfBootstrapping` | 1000 | 重采样次数 |
| `NumberOfThreadsForBootstrapping` | 8 | 并行线程数 |

### 降维规则

75 个采样点压缩为 25 个特征，每 3 个相邻点取算术平均：

```csharp
double num = (double)NumberOfPointsToAnalyze / (double)extractedFeatures;  // 75/25 = 3
for (int i = FirstIndexToAnalyze; i < extractedFeatures; i++)
{
    int start = (int)((double)i * num);
    double sum = 0.0;
    for (int j = start; j < start + (int)num; j++) { sum += epoch[j]; }
    array[i] = sum / num;
}
```

为什么要降维：T² 需要协方差矩阵可逆，而 25×25 的协方差矩阵在 200 个样本下已经足够稳定（样本数/维数 = 8:1）；若直接用 75 维，样本数/维数降到 2.7:1，矩阵接近奇异，逆矩阵数值不稳定，T² 会被噪声主导。

3 点平均相当于一个 3 点矩形窗低通，截止频率约为 `f_s/6 = 8000 Hz`，远高于 ABR 的关注频段（<3000 Hz），因此这一步几乎不损失信号，只损失噪声自由度。

## 8.3 T² 统计量

### 定义

设第 i 个扫描提取出的特征向量为 `x_i ∈ R^p`（p = 25），共 n 个扫描：

```
x̄ = (1/n) Σ x_i
S = (1/(n−1)) Σ (x_i − x̄)(x_i − x̄)<sup>T</sup>
T² = n · x̄<sup>T</sup> S⁻¹ x̄
```

代码直接对应：

```csharp
private double CalculateRecursiveApproximationCovarianceMatrix(Matrix<double> input)
{
    averageVector = ((runs - 1) * averageVector + input.ColumnSums() / input.RowCount) / runs;
    previouslyCovarianceMatrix = GetRecursiveCovarianceMatrix(input);
    Matrix<double> matrix = previouslyCovarianceMatrix.Inverse();
    return runs * input.RowCount * averageVector * matrix * averageVector;
}
```

### 三种协方差算法

`CovarianceCalculationMethod` 提供三种实现，默认用第三种：

| 方法 | 协方差来源 | 特点 |
| --- | --- | --- |
| `Full` | 当前全部特征的经典样本协方差 | 最准，内存 O(p²)，需保存全部历史 |
| `RecursiveFull` | Welford 式逐点递推更新 | 在线、数值稳定 |
| `RecursiveApproximation`（默认） | 每轮样本协方差与历史协方差的等权递推 | 计算量最小，对早期轮次有平滑 |

递推版本的关键式：

```csharp
private Matrix<double> GetRecursiveCovarianceMatrix(Matrix<double> input)
{
    Vector<double> average = input.ColumnSums() / input.RowCount;
    Matrix<double> covariance = GetCovarianceMatrix(input, average);
    return ((runs - 1) * previouslyCovarianceMatrix + covariance) / runs;
}
```

即 `S_runs = ((runs−1)·S_prev + S_current) / runs`，对所有历史轮次做等权平均。

注意默认实现中的 `T² = runs · n · x̄<sup>T</sup> S⁻¹ x̄` 使用了 `runs`（累计轮数）作为放大因子，而 `x̄` 是所有历史轮次的递推平均。这是一个带历史信息的近似形式，不同于经典的单批 T²。复现时必须照此实现，否则阈值对不上。

## 8.4 从 T² 到 F 统计量

T² 与 F 分布的经典关系是：

```
F = (n − p) / (p · (n − 1)) · T²
F ~ F(p, n − p)
```

代码两处实现同一变换：

```csharp
double testValue = ht2 * (num - (double)numberOfExtractedFeatures)
                   / numberOfExtractedFeatures / (num - 1.0);
```

与

```csharp
double n = numberOfEpochsForHT2Calculation;   // 200
int l = NumberOfExtractedFeatures;           // 25
return d * (n - l) / l / (n - 1.0);
```

代入 n = 200、p = 25：系数 = 175 / (25 × 199) ≈ 0.03518。即 T² 约需达到 28.4 才对应 F = 1。

### p 值

两种路径：

- `Bootstrap == None`：用 F 分布解析计算

```csharp
FisherSnedecor f = new FisherSnedecor(p, n - p);
double pValue = 1.0 - f.CumulativeDistribution(T² * (n - p) / (p * (n - 1)));
```

- `Bootstrap == FrequencyDomain`（默认）：用经验零分布

```csharp
public static double CalculatePValue(double testValue, double[] bootstrappedValues)
{
    Array.Sort(bootstrappedValues);
    int idx = Array.BinarySearch(bootstrappedValues, testValue);
    if (idx >= 0) return 1.0 - (double)idx / bootstrappedValues.Length;
    idx = ~idx + 1;
    if (idx >= bootstrappedValues.Length) return 1.0 / bootstrappedValues.Length;
    return 1.0 - (double)idx / bootstrappedValues.Length;
}
```

这是标准的经验 p 值：排序后取测试值的分位位置。注意下界被钳在 `1/N_boot`（1000 次重采样时即 0.001），不会出现 p = 0。

## 8.5 零分布的构造：频域相位随机化

默认的零分布不是解析 F 分布，而是**从实测数据自身生成的替代数据**（surrogate）。原因很实际：真实 EEG 噪声不是高斯的，也不平稳，解析分布会给出偏小的 p 值。

`HotellingT2BootstrappingFrequencyDomain` 的流程：

1. 把所有扫描拼接成一条长序列，减去每个扫描的均值，得到"纯噪声"序列。
2. 用 Hann 窗（1024 点、步长 512）做分段周期图，估计该序列的功率谱密度 `psdEst`。
3. 用 RMS 包络对噪声做幅度归一（`rs = 数据 / 包络`），使噪声近似平稳。
4. 生成 1000 组替代序列：频域幅度取 `sqrt(Exp(1) · PSD · Δf)`，相位取均匀随机；逆 FFT 回时域。

```csharp
double angle = randomGenerator.NextAngle();
double amplitude = Math.Sqrt(randomGenerator.NextDouble() * psdEst[i] * num2) * count;
```

5. 对每组替代序列重算 T²，得到 1000 个零分布值。

相位随机化保留了功率谱（因而保留了噪声的频域结构），但破坏了时间结构。若真实噪声在时间上有相关性（例如肌电爆发），替代数据会丢这部分结构，导致零分布略窄、p 值略小——这是该方法的已知偏差方向。

> 实现细节：随机数种子固定为 `1234567890`。因此同一批输入每次运行得到**完全相同**的零分布与 p 值，结果可复现、可审计。这一点对注册申报很重要，也意味着不能用"多次运行取平均"来平滑 p 值。

## 8.6 序贯检验与 CGST 边界

### 为什么要序贯

ABR 测量可能需要几分钟。若每次都等固定扫描数再做判读，会浪费时间；若每来一批数据就判一次，多重比较会让假阳性率飙升（判 20 次、每次 α = 0.05，整体误报率接近 64%）。

Eclipse 采用**分组序贯检验**（Group Sequential Test）：把总扫描数分成 K = 10 个阶段，每阶段结束时做一次判读，用预先设计好的边界控制整体 α。

### CGST 的构造

`CGSTValues` 的构造逻辑是整章最精妙的一段。当 α 不是 5% 或 1%，或阶段数超出预计算表范围时，运行时现场生成边界：

```csharp
Vector<double> chiSq = new DenseVector(CalculateChiSq(2));   // χ²₂ 密度，0~80，步长 0.001
Vector<double> v = chiSq / chiSq.Sum();                       // 归一化为概率质量

double[] alpha_i = Enumerable.Repeat(alphaValue / numK, numK).ToArray();  // α 均分
efficacyValues[0] = -2.0 * Math.Log(alpha_i[0]);              // -2 ln(α/K)
```

第一步边界的解析解：`-2 ln(α/K)`。这是因为 χ²₂ 变量的生存函数是 `exp(-x/2)`，令其等于 α/K 即得 `x = -2 ln(α/K)`。

后续边界用**卷积递推**：把已验证通过的区间的概率质量置零，与 χ²₂ 密度做卷积，重新归一化，再找累积概率等于剩余 α 的位置：

```csharp
for (double t = num; t < denseVector.Count; t += 1.0) denseVector[(int)t] = 0.0;  // 截断已通过区
for (int k = 0; k < num2; k++) denseVector[k] = 0.0;                              // 截断无效区
Vector<double> conv = Convolution(v, denseVector);                                 // FFT 卷积
conv /= conv.Sum() / (1.0 - futilitySum - alphaSum);                               // 重归一
efficacyValues[i] = FindIndex(conv, conv.Sum() - alpha_i[i]) / 1000.0;
```

卷积用 FFT 实现（`NextPowerOf2` 补零到 2 的幂），因为直接卷积 80001 点 × 10 次太慢。

### 有效性边界与无效性边界

| 边界 | 含义 | 构造 |
| --- | --- | --- |
| Efficacy（有效性） | 累积证据超过此值 → 判定"有响应"，提前结束 | `-2ln(α/K)` 起，卷积递推 |
| Futility（无效性） | 累积证据低于此值 → 判定"无响应"，提前结束 | 前 K−1 阶段为 0，最后一阶段为 `(1−α)/(K−K₀)` |

无效性边界的设计是"前 9 个阶段不设下界，只在第 10 阶段、即数据用尽时给出最终判据"。这避免了"过早判定无响应"导致的漏诊——临床上漏掉一个真实存在的 ABR 比多做几分钟测量严重得多。

### 预计算表

当 α 恰为 5% 或 1% 且 K ≤ 50 时，直接查表，跳过上述计算：

```csharp
if (Math.Abs(alphaValue - 0.05) < 1E-08 && numK >= 1 && numK < Table5Pct.Length)
    efficacyValues = new DenseVector(PreComputedCGSTValues.Table5Pct[numK - 1]);
else if (Math.Abs(alphaValue - 0.01) < 1E-08 && numK >= 1 && numK < Table1Pct.Length)
    efficacyValues = new DenseVector(PreComputedCGSTValues.Table1Pct[numK - 1]);
else
    GenerateCriticalDecisionBoundaries();
```

表是 `double[50][]` 的锯齿数组，第 k 行（索引 k−1）有 k 个值，对应 k 个阶段的边界。前两行在源码中直接以字面量给出：

```csharp
array[0] = new double[1] { 9.2103 };              // K=1, α=1%
array[1] = new double[2] { 10.5966, 13.931 };     // K=2, α=1%
```

与生成规则对照验证：

| K | α | 第一边界 `-2ln(α/K)` | 表中值 | 一致性 |
| --- | --- | --- | --- | --- |
| 1 | 1% | `-2ln(0.01) = 9.2103` | 9.2103 | ✓ |
| 2 | 1% | `-2ln(0.005) = 10.5966` | 10.5966 | ✓ |
| 1 | 5% | `-2ln(0.05) = 5.9915` | 5.9915 | ✓ |
| 10 | 5% | `-2ln(0.005) = 10.5966` | 表中首值 | ✓ |

表中后续列（如 K=2 的第二边界 13.931）由卷积递推得到，比第一边界高约 31%。这个增量就是多重比较的代价，也是序贯检验存在的意义。

## 8.7 累积证据统计量

Eclipse 不使用经典的"标准化偏差"形式，而是**累积对数 p 值**：

```csharp
sumOfLogPValues -= 2.0 * Math.Log(pValue);
```

累积量 `Σ(−2 ln p_i)` 在零假设下服从 χ²(2k)，这是 Fisher 合并 p 值法。把它与 CGST 边界比较：

```csharp
if (sumOfLogPValues >= efficacyValue) result = HotellingT2CGSTResult.Efficacy;
else if (sumOfLogPValues <= futilityValue) result = HotellingT2CGSTResult.Futility;
else result = HotellingT2CGSTResult.Ambiguous;
```

三种结论的含义：

| 结论 | 判据 | 软件行为 |
| --- | --- | --- |
| `Efficacy` | 累积证据 ≥ 有效性边界 | 判定"可引出"，允许提前停止 |
| `Futility` | 累积证据 ≤ 无效性边界 | 判定"未引出"，建议停止 |
| `Ambiguous` | 两者之间 | 继续采集 |

## 8.8 阶段推进

```csharp
numberOfEpochsForEachStage = (double)MaxNumberOfEpochs / (double)NumberOfCgstStages;  // 4000/10 = 400
```

每 400 个扫描完成一阶段，每 200 个扫描完成一次统计检验。即一阶段含两次检验，两个 p 值计入累积量后再与边界比较一次。

`CalculateStagesStatistics` 每次进入时重建 `HotellingT2Statistics` 实例，即协方差与均值在阶段之间**清零重算**，不跨阶段累积。这意味着每个阶段独立估计噪声协方差，对噪声水平变化更敏感，代价是早期阶段的协方差估计方差较大。

## 8.9 计算量与实时性

单次统计检验的开销：

- 特征提取：200 次 × 75 点累加，可忽略。
- 协方差矩阵求逆：25×25 矩阵，约 1.5×10⁴ 次浮点运算，可忽略。
- 频域 bootstrap：1000 组替代序列，每组一次 4096 点 FFT（补零后）+ 一次 T² 计算，分 8 线程并行。

瓶颈在 bootstrap：1000 × (4096 点 FFT ≈ 5×10⁴ flops + 25×25 求逆) ≈ 10⁸ flops，单核约 0.2 s，8 线程约 30 ms。因此每 200 个扫描（约 20–40 s 采集时间）做一次检验，实时性充裕。

## 8.10 与解析方法的差异

把默认配置理解为"用解析 F 分布"，是复现时最常见的错误。两者的差异：

| 方面 | 解析 F 分布 | 频域 bootstrap（默认） |
| --- | --- | --- |
| 零假设 | 噪声为高斯白噪声 | 噪声为任意线性过程，谱结构已知 |
| p 值分辨率 | 连续 | 1/1000 = 0.001 的下限 |
| 计算量 | 极小 | 大 |
| 对噪声相关性的处理 | 无 | 由 PSD 隐式保留 |
| 可复现性 | 完全 | 完全（种子固定） |

> **神经网络替代机会 NN-2：响应判定**
> 当前判读建立在"波形投影到 25 维特征 + 序贯检验"之上。可改用一维卷积网络直接对平均波形（或整段扫描序列）做二分类，输出"有响应"的概率。潜在收益：无需人工设定分析窗、特征维数、α 与阶段数，能同时利用时域形态（波 V 的宽度、波 I–V 间期）与频域结构。障碍：需要金标准标注（由经验丰富的判读者对所有波形做盲法标注），且必须与现有统计基线做前瞻性对比，证明在相同假阳性率下灵敏度更高。在获得这类证据前，统计基线仍是更稳妥的路径。详见附录 B。

{{PAGEBREAK}}
