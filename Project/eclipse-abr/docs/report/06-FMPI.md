# 第 9 章 FMPI 频域检测与质量评分

## 9.1 定位与分工

`FMPI` 在软件中承担两个角色：

- **质量评分器**：为每条平均波形输出一个 `QualityMeasure`，含 F 值、临界值、p 值、SNR、残余噪声、自由度、是否通过。界面上的"质量"指示与判读结论都来自它。
- **加权平均器**：`FmpiAverage` 用同一套加权逻辑生成平均波形，使波形与评分严格同源。

与第 8 章的 Hotelling T² 相比，两者是**互补而非替代**关系：

| 维度 | Hotelling T² | FMPI |
| --- | --- | --- |
| 判据形式 | 多维均值是否偏离零 | ROI 内方差与噪声方差之比 |
| 数据域 | 时域特征向量 | 时域波形 + 频域 PSD 估自由度 |
| 输出 | 序贯结论（有效/无效/待定） | 连续质量指标 + 是否通过 |
| 时间尺度 | 数百次扫描的序贯检验 | 每 2 次扫描一次的滚动更新 |
| 主要用途 | 自动判读、提前终止 | 质量监控、波形合并权重 |

## 9.2 分块与更新节奏

`FMPI` 以"块"为单位推进，块大小由 `AnalyzerSettings.BlockSize` 决定，ABR 路径上为 2：

```csharp
public ValueTuple<QualityMeasure, double[]> AddEpoch(double[] epoch)
{
    currentBlock.Add(epoch);
    if (currentBlock.Count >= epochsInBlock)
    {
        List<double[]> block = currentBlock.ToList();
        currentBlock.Clear();
        lastQualityMeasure = block.Select(CalculateDetectorResult).Last();
    }
    return new ValueTuple<QualityMeasure, double[]>(lastQualityMeasure, currentAverage);
}
```

注意两点：

- 块内每个扫描都会更新加权平均与质量指标，但**只返回块内最后一个扫描的结果**。因此 2 个扫描一块时，返回的是第 2 个扫描后的状态。
- `currentAverage` 始终是全部已接受扫描的加权平均，不是块内平均。这是一个**全局递推平均**，每来一个扫描就更新一次。

默认上限 `numberOfBlocks = 100`，配合 `blockSize = 2` 即 200 次扫描后停止更新统计。

## 9.3 加权平均的实现

### 权重

```csharp
private static double CalculateWeight(double[] epoch)
{
    return 1.0 / Statistics.Variance(epoch);
}
```

即单个扫描的权重为其全段样本方差的倒数。扫描内的方差主要反映噪声功率（诱发电位幅度远小于噪声），所以噪声大的扫描权重小。

### 递推更新

```csharp
public double[] CalculateAverage(double[] epoch, double weight)
{
    double totalWeight = weights.Sum();               // 已包含本次
    double previousWeights = totalWeight - weight;
    return currentAverage.Select((d, i) =>
        (d * previousWeights + epoch[i] * weight) / totalWeight).ToArray();
}
```

展开即 `ŷ[n] = Σ w_i x_i[n] / Σ w_i`，与第 7 章的 `GenericAverage` 同构，区别只在权重定义（这里用**单个扫描**的方差，而非块方差）。

### 残余噪声

```csharp
double residualNoise = Math.Sqrt(1.0 / Enumerable.Sum(weights));
```

这是加权平均残余噪声的标准估计：`σ_resid = 1/√(Σw)`。若各扫描噪声相同、权重均为 `1/σ²`，则 `σ_resid = σ/√N`，与理论一致。

## 9.4 F 值的定义

```csharp
private ValueTuple<double, double> CalculateFValueAndSnr(IEnumerable<double> average, double residualNoise)
{
    double variance = Statistics.Variance(
        average.Skip(startIndex).Take(endIndex - startIndex + 1)) / Math.Pow(residualNoise, 2.0);
    double snr = Math.Max(variance - 1.0, 0.0);
    return new ValueTuple<double, double>(variance, snr);
}
```

即：

```
F = Var(ŷ[ROI]) / σ_resid²
SNR = max(F − 1, 0)
```

含义非常直观：分子是平均波形在感兴趣区内的起伏（信号 + 残余噪声），分母是残余噪声功率。若没有真实响应，`Var(ŷ)` 的期望就是 `σ_resid²`，F 的期望为 1；有响应时 F 大于 1。

`SNR = F − 1` 是"信号功率与噪声功率之比"的无偏形式减去基线，因此 SNR 恒非负。界面上显示的 SNR 就是这一项，单位是线性比值（不是 dB）。

ROI 默认 `[50, 300]`（在 500 Hz 采样下为 100–600 ms）。这个窗口必须覆盖被检成分的潜伏期范围，否则分子只包含噪声。

## 9.5 自由度的两级估计

F 分布需要两个自由度，这里的估计方式体现了"频域有效自由度"的思想。

### 分子自由度

```csharp
private double CalculateNumeratorDof(double[] epoch, double weight)
{
    double mean = epoch.Average();
    double[] zeroMean = epoch.Select(d => d - mean).ToArray();
    double totalWeight = weights.Sum();
    double previousWeights = totalWeight - weight;
    double[] psd = dofCalculator.CalculateNumeratorPsd(zeroMean);
    numeratorPsd = numeratorPsd.Select((d, i) =>
        (d * previousWeights + psd[i] * weight) / totalWeight).ToArray();
    return Math.Min(dofCalculator.DofFromPsdOrWeights(numeratorPsd), epoch.Length);
}
```

`CalculateNumeratorPsd` 对一个扫描做 FFT 后取功率谱，乘以长度归一：

```csharp
Fourier.Forward(re, im);
return re.Select((i, j) => (i * i + im[j] * im[j]) * re.Length)
         .Take(longEpoch.Length / 2 + 1).ToArray();
```

再对该 PSD 求有效自由度：

```csharp
public double DofFromPsdOrWeights(double[] psd)
{
    double num = Math.Pow(psd.Sum(), 2.0);
    double den = psd.Select(d => d * d).Sum();
    return 2.0 * num / den;
}
```

**有效自由度公式**：`dof = 2(Σp_i)² / Σp_i²`。这是 Satterthwaite 近似：若 PSD 是 K 个独立周期的平均，其等效自由度就是 `2K`；当各频点功率不等时，该式给出"等效的独立观测数"。谱越平坦，自由度越大（越多频点独立贡献）；谱越尖锐，自由度越小（能量集中，有效观测少）。

### 分母自由度

```csharp
dofDenominator = dofCalculator.DofFromPsdOrWeights(weights.ToArray()) * DofNumerator;
```

分母自由度 = 权重序列的有效自由度 × 分子自由度。权重序列的有效自由度反映"加权平均实际等效于多少次等权平均"：权重越均匀，有效次数越接近实际扫描数；权重差异越大，有效次数越小。

于是 F 分布为 `F(dofNum, dofDenom)`，其中 `dofNum` 还被按 ROI 占比缩放：

```csharp
DofNumerator = CalculateNumeratorDof(epoch, weight) * (endIndex - startIndex) / epoch.Length;
```

只有 ROI 内的频点参与检验，自由度按长度比例缩减，避免用全段自由度去评价局部窗口。

## 9.6 临界值与通过判定

```csharp
double criticalF = FisherSnedecor.InvCDF(DofNumerator, dofDenominator, 1.0 - iterationCorrectedAlpha);
double testValue = fValue / criticalF;
if (testValue >= 1.0 && weights.Count % epochsInBlock == 0) hasPassed = true;
```

`testValue` 是**归一化后的 F 值**：等于 1 表示恰好落在临界值上，大于 1 表示超过临界值。界面上的"测试值"就是这个数，比原始 F 值更直观。

`hasPassed` 一旦置真就**不再回退**。这是刻意的设计：判读结论不应因为后续几个噪声大的扫描而翻转。代价是无法反映"后来变差"，所以界面上另有实时的 F 值曲线供参考。

## 9.7 α 校正：把"通过率"翻译成"单次显著水平"

用户设置的是判据（`PassCriteria`：99%、98%、97.5%、97%、96%、95%），含义是"整体判读结论的可信度"。要把它换算成单次检验的 α：

```csharp
public static double GetCorrectedAlpha(double passRate, double iterations)
{
    return 1.0 - Math.Pow(passRate, 1.0 / iterations);
}
```

这是 **Šidák 校正**：若做 K 次独立检验、希望全部不误报的概率为 `passRate`，则单次 α 应为 `1 − passRate^(1/K)`。

代入 `passRate = 0.95`、`iterations = 100`：`α_corrected = 1 − 0.95^0.01 ≈ 5.13×10⁻⁴`。即单次检验必须达到 p < 0.0005 才算通过，整体误报率才控制在 5%。

| 判据 | passRate | 100 次检验的单次 α |
| --- | --- | --- |
| Pass99Pct | 0.99 | 1.005×10⁻⁴ |
| Pass98Pct | 0.98 | 2.020×10⁻⁴ |
| Pass975Pct | 0.975 | 2.531×10⁻⁴ |
| Pass97Pct | 0.97 | 3.046×10⁻⁴ |
| Pass96Pct | 0.96 | 4.083×10⁻⁴ |
| Pass95Pct | 0.95 | 5.129×10⁻⁴ |

## 9.8 p 值的显示校正

直接显示原始 p 值会产生一个用户理解障碍：判据设为 95% 时，一个 p = 0.02 的检验明明小于 0.05，为什么没通过？

软件的做法是把 p 值**重新标度**，使"临界点"恰好映射到判据数值：

```csharp
public static double GetCorrection(double fValue, double dofX1, double dofX2, double passRate, double actualAlpha)
{
    double p = FisherSnedecor.CDF(dofX1, dofX2, fValue);
    double corrected = (p <= 1.0 - actualAlpha)
        ? p * passRate / (1.0 - actualAlpha)
        : (p - (1.0 - actualAlpha)) * (1.0 - passRate) / actualAlpha + passRate;
    return Math.Max(corrected, 1E-06);
}
```

这是一条分段线性映射，三个固定点决定一切：

```
p = 0                → p' = 0
p = 1 − actualAlpha  → p' = passRate      ← 临界点
p = 1                → p' = 1
```

代入 `passRate = 0.95`、`actualAlpha = 5.13×10⁻⁴`：临界点 `p = 0.999487` 映射为 `p' = 0.95`。于是界面上的"p 值"只要 ≥ 0.95 就是通过，与判据设置的数字直接对应，不再需要用户心算。

下界钳在 `1×10⁻⁶`，避免 `log(0)` 与显示 "0.0"。

## 9.9 与 Hotelling 判读的关系

两条判读路径在软件中并行运行、互不覆盖：

- `FmpiDetector` 每块更新 `QualityMeasure`，用于界面质量指示与波形合并的权重。
- `HotellingT2Algorithm` 每 200 个扫描更新一次序贯结论，用于自动判读与提前终止建议。

最终结论由上层（`EpMeasurement`）综合：Hotelling 给出"有效/无效/待定"，FMPI 给出"通过/未通过"，两者不一致时以 FMPI 的质量数值为准做人工复核提示。这种双轨设计在临床上等同于"机器给建议、判读者做确认"。

## 9.10 复现要点

三个最容易出错的地方：

- **权重用扫描方差，不是块方差**。`FmpiDetector` 用单扫描方差，`BayesianAverage` 用块方差，两者不可混用。
- **自由度是两级估计**，且分子自由度按 ROI 比例缩放。直接取 `dof = n − 1` 会让临界值差一个数量级。
- **p 值经过两次变换**：先由 F 分布得到原始 p，再经分段线性校正为"判据口径"的 p。若只实现第一次变换，界面数值无法对齐。

{{PAGEBREAK}}
