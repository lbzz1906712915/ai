using System;
using System.Collections.Generic;
using System.Linq;
using System.Runtime.CompilerServices;
using Demant.Interface.Hardware.Ep.Data;
using Demant.PlatformInternal.EpCore.Analyzers;
using Demant.PlatformInternal.EpCore.Data;

namespace Demant.PlatformInternal.EpCore.AveragingMethods;

internal class GenericWeightedAverage : Object, IAverageMethod, IAnalyzer
{
	[CompilerGenerated]
	private sealed class _003C_003Ec__DisplayClass20_0 : Object
	{
		public int n;

		public double[] sumOfX;

		internal double _003CCalculateWeight_003Eb__0(double d, int i)
		{
			return (d / (double)n - Math.Pow(sumOfX[i] / (double)n, 2.0)) * (double)n / (double)(n - 1);
		}
	}

	[CompilerGenerated]
	private sealed class _003C_003Ec__DisplayClass20_1 : Object
	{
		public double[] epoch;

		internal double _003CCalculateWeight_003Eb__1(double d, int i)
		{
			return d + epoch[i];
		}

		internal double _003CCalculateWeight_003Eb__2(double d, int i)
		{
			return d + Math.Pow(epoch[i], 2.0);
		}
	}

	private readonly GenericAverage ipsiAverageCalculator;

	private readonly GenericAverage ipsiAAverageCalculator;

	private readonly GenericAverage ipsiBAverageCalculator;

	private readonly GenericAverage contraAverageCalculator;

	private readonly GenericAverage contraAAverageCalculator;

	private readonly GenericAverage contraBAverageCalculator;

	private readonly List<double> weights = new List<double>();

	private readonly int blockSize;

	private readonly int dataSize;

	private readonly List<double[]> ipsiBlock = new List<double[]>();

	private readonly List<double[]> ipsiABlock = new List<double[]>();

	private readonly List<double[]> ipsiBBlock = new List<double[]>();

	private readonly List<double[]> contraBlock = new List<double[]>();

	private readonly List<double[]> contraABlock = new List<double[]>();

	private readonly List<double[]> contraBBlock = new List<double[]>();

	public GenericWeightedAverage(int dataSize, int blockSize)
	{
		ipsiAverageCalculator = new GenericAverage(dataSize);
		ipsiAAverageCalculator = new GenericAverage(dataSize);
		ipsiBAverageCalculator = new GenericAverage(dataSize);
		contraAverageCalculator = new GenericAverage(dataSize);
		contraAAverageCalculator = new GenericAverage(dataSize);
		contraBAverageCalculator = new GenericAverage(dataSize);
		this.dataSize = dataSize;
		this.blockSize = blockSize;
	}

	public AnalyzerData Process(AnalyzerData analyzerData)
	{
		ipsiBlock.Add(analyzerData.ABuffer.IpsiData.Data);
		ipsiBlock.Add(analyzerData.BBuffer.IpsiData.Data);
		ipsiABlock.Add(analyzerData.ABuffer.IpsiData.Data);
		ipsiBBlock.Add(analyzerData.BBuffer.IpsiData.Data);
		contraBlock.Add(analyzerData.ABuffer.ContraData.Data);
		contraBlock.Add(analyzerData.BBuffer.ContraData.Data);
		contraABlock.Add(analyzerData.ABuffer.ContraData.Data);
		contraBBlock.Add(analyzerData.BBuffer.ContraData.Data);
		if (ipsiBlock.Count >= blockSize)
		{
			double num = CalculateWeight(ipsiBlock);
			double[] totalAverage = AddToAverage(ipsiBlock, num, ipsiAverageCalculator);
			double[] averageA = AddToAverage(ipsiABlock, num, ipsiAAverageCalculator);
			double[] averageB = AddToAverage(ipsiBBlock, num, ipsiBAverageCalculator);
			double[] totalAverage2 = AddToAverage(contraBlock, num, contraAverageCalculator);
			double[] averageA2 = AddToAverage(contraABlock, num, contraAAverageCalculator);
			double[] averageB2 = AddToAverage(contraBBlock, num, contraBAverageCalculator);
			weights.Add(num);
			CalculateBackgroundNoise();
			AverageData averageData = new AverageData(totalAverage, averageA, averageB);
			AverageData averageData2 = new AverageData(totalAverage2, averageA2, averageB2);
			ipsiBlock.Clear();
			ipsiABlock.Clear();
			ipsiBBlock.Clear();
			contraBlock.Clear();
			contraABlock.Clear();
			contraBBlock.Clear();
			return analyzerData.SetAverageData(new AverageData[2] { averageData, averageData2 });
		}
		return analyzerData;
	}

	public void Reset()
	{
		ipsiAverageCalculator.Reset();
		ipsiAAverageCalculator.Reset();
		ipsiBAverageCalculator.Reset();
		contraAverageCalculator.Reset();
		contraAAverageCalculator.Reset();
		contraBAverageCalculator.Reset();
		weights.Clear();
	}

	private double[] AddToAverage(List<double[]> block, double weight, GenericAverage averageCalculator)
	{
		//IL_000d: Unknown result type (might be due to invalid IL or missing references)
		//IL_0012: Unknown result type (might be due to invalid IL or missing references)
		double[] result = (double[])(object)new Double[dataSize];
		Enumerator<double[]> enumerator = block.GetEnumerator();
		try
		{
			while (enumerator.MoveNext())
			{
				double[] current = enumerator.Current;
				result = averageCalculator.CalculateAverage(current, weight);
			}
			return result;
		}
		finally
		{
			((IDisposable)enumerator).Dispose();
		}
	}

	private double CalculateBackgroundNoise()
	{
		return Math.Sqrt(1.0 / (Enumerable.Sum((IEnumerable<double>)(object)weights) * (double)blockSize));
	}

	private double CalculateWeight(List<double[]> block)
	{
		//IL_005a: Unknown result type (might be due to invalid IL or missing references)
		//IL_005f: Unknown result type (might be due to invalid IL or missing references)
		_003C_003Ec__DisplayClass20_0 CS_0024_003C_003E8__locals0 = new _003C_003Ec__DisplayClass20_0();
		CS_0024_003C_003E8__locals0.sumOfX = Enumerable.ToArray<double>(Enumerable.Repeat<double>(0.0, dataSize));
		IEnumerable<double> val = Enumerable.Repeat<double>(0.0, dataSize);
		CS_0024_003C_003E8__locals0.n = block.Count;
		if (block.Count < 2)
		{
			return 1.7976931348623157E+308;
		}
		Enumerator<double[]> enumerator = block.GetEnumerator();
		try
		{
			while (enumerator.MoveNext())
			{
				_003C_003Ec__DisplayClass20_1 CS_0024_003C_003E8__locals1 = new _003C_003Ec__DisplayClass20_1();
				CS_0024_003C_003E8__locals1.epoch = enumerator.Current;
				CS_0024_003C_003E8__locals0.sumOfX = Enumerable.ToArray<double>(Enumerable.Select<double, double>((IEnumerable<double>)(object)CS_0024_003C_003E8__locals0.sumOfX, (Func<double, int, double>)((double d, int i) => d + CS_0024_003C_003E8__locals1.epoch[i])));
				val = Enumerable.Select<double, double>(val, (Func<double, int, double>)((double d, int i) => d + Math.Pow(CS_0024_003C_003E8__locals1.epoch[i], 2.0)));
			}
		}
		finally
		{
			((IDisposable)enumerator).Dispose();
		}
		double[] array = Enumerable.ToArray<double>(Enumerable.Select<double, double>(val, (Func<double, int, double>)((double d, int i) => (d / (double)CS_0024_003C_003E8__locals0.n - Math.Pow(CS_0024_003C_003E8__locals0.sumOfX[i] / (double)CS_0024_003C_003E8__locals0.n, 2.0)) * (double)CS_0024_003C_003E8__locals0.n / (double)(CS_0024_003C_003E8__locals0.n - 1))));
		return 1.0 / Enumerable.Average((IEnumerable<double>)(object)array);
	}
}
