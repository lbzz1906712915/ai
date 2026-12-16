using System;
using System.Collections.Generic;
using System.Linq;
using System.Runtime.CompilerServices;
using Demant.Interface.Hardware.Ep.Data;
using Demant.Interface.Hardware.Ep.Definitions;
using Demant.PlatformInternal.EpCore.Analyzers;
using Demant.PlatformInternal.EpCore.Data;
using Demant.PlatformInternal.EpCore.MathTools;

namespace Demant.PlatformInternal.EpCore.AveragingMethods;

public class NormalAverage : Object, IAverageMethod, IAnalyzer
{
	private readonly double[] sumIpsiAll;

	private readonly double[] sumIpsiA;

	private readonly double[] sumIpsiB;

	private readonly double[] sumContraAll;

	private readonly double[] sumContraA;

	private readonly double[] sumContraB;

	private int numberOfDataSets;

	private readonly int dataSize;

	private readonly double[] ipsiVariancePoints;

	private readonly double[] contraVariancePoints;

	public double QualityMeasure => 0.0;

	[field: CompilerGenerated]
	public int[] SinglePoints
	{
		[CompilerGenerated]
		private get;
		[CompilerGenerated]
		set;
	}

	[field: CompilerGenerated]
	public List<int> SignalVariancePoints
	{
		[CompilerGenerated]
		get;
		[CompilerGenerated]
		set;
	}

	[field: CompilerGenerated]
	public int NumberOfAveragesInEachDataSet
	{
		[CompilerGenerated]
		private get;
		[CompilerGenerated]
		set;
	}

	public AverageType AverageType => AverageType.Normal;

	public NormalAverage(int dataSize)
	{
		this.dataSize = dataSize;
		sumIpsiAll = (double[])(object)new Double[dataSize];
		sumIpsiA = (double[])(object)new Double[dataSize];
		sumIpsiB = (double[])(object)new Double[dataSize];
		sumContraAll = (double[])(object)new Double[dataSize];
		sumContraA = (double[])(object)new Double[dataSize];
		sumContraB = (double[])(object)new Double[dataSize];
		ipsiVariancePoints = (double[])(object)new Double[400000];
		contraVariancePoints = (double[])(object)new Double[400000];
		NumberOfAveragesInEachDataSet = 1;
		SinglePoints = (int[])(object)new Int32[0];
	}

	public AnalyzerData Process(AnalyzerData analyzerData)
	{
		BufferPart aBuffer = analyzerData.ABuffer;
		BufferPart bBuffer = analyzerData.BBuffer;
		SinglePointsData singlePointsData = analyzerData.SinglePointsData;
		double[] data = aBuffer.IpsiData.Data;
		double[] data2 = aBuffer.ContraData.Data;
		double[] data3 = bBuffer.IpsiData.Data;
		double[] data4 = bBuffer.ContraData.Data;
		double[] ipsiVarianceData = singlePointsData.ABufferSinglePoints[0];
		double[] contraVarianceData = singlePointsData.ABufferSinglePoints[1];
		double[] ipsiVarianceData2 = singlePointsData.BBufferSinglePoints[0];
		double[] contraVarianceData2 = singlePointsData.BBufferSinglePoints[1];
		numberOfDataSets++;
		AddToAverageA((IReadOnlyList<double>)(object)data, (IReadOnlyList<double>)(object)data2);
		AddToAverageB((IReadOnlyList<double>)(object)data3, (IReadOnlyList<double>)(object)data4);
		AddToVariancePoints((IReadOnlyList<double>)(object)ipsiVarianceData, (IReadOnlyList<double>)(object)contraVarianceData, aBuffer: true);
		AddToVariancePoints((IReadOnlyList<double>)(object)ipsiVarianceData2, (IReadOnlyList<double>)(object)contraVarianceData2, aBuffer: false);
		double[] totalAverage = Enumerable.ToArray<double>(Enumerable.Select<double, double>((IEnumerable<double>)(object)sumIpsiAll, (Func<double, double>)([CompilerGenerated] (double d) => d / (double)(2 * numberOfDataSets))));
		double[] averageA = Enumerable.ToArray<double>(Enumerable.Select<double, double>((IEnumerable<double>)(object)sumIpsiA, (Func<double, double>)([CompilerGenerated] (double d) => d / (double)numberOfDataSets)));
		double[] averageB = Enumerable.ToArray<double>(Enumerable.Select<double, double>((IEnumerable<double>)(object)sumIpsiB, (Func<double, double>)([CompilerGenerated] (double d) => d / (double)numberOfDataSets)));
		Enumerable.ToArray<double>(Enumerable.Select<double, double>((IEnumerable<double>)(object)sumContraAll, (Func<double, double>)([CompilerGenerated] (double d) => d / (double)(2 * numberOfDataSets))));
		Enumerable.ToArray<double>(Enumerable.Select<double, double>((IEnumerable<double>)(object)sumContraA, (Func<double, double>)([CompilerGenerated] (double d) => d / (double)numberOfDataSets)));
		Enumerable.ToArray<double>(Enumerable.Select<double, double>((IEnumerable<double>)(object)sumContraB, (Func<double, double>)([CompilerGenerated] (double d) => d / (double)numberOfDataSets)));
		return analyzerData.SetAverageData(new AverageData[1]
		{
			new AverageData(totalAverage, averageA, averageB)
		});
	}

	public void Reset()
	{
		Array.Clear((Array)(object)sumIpsiAll, 0, dataSize);
		Array.Clear((Array)(object)sumIpsiA, 0, dataSize);
		Array.Clear((Array)(object)sumIpsiB, 0, dataSize);
		Array.Clear((Array)(object)sumContraAll, 0, dataSize);
		Array.Clear((Array)(object)sumContraA, 0, dataSize);
		Array.Clear((Array)(object)sumContraB, 0, dataSize);
		numberOfDataSets = 0;
	}

	public double BackgroundNoise(double[] variancePoints)
	{
		if (NumberOfAveragesInEachDataSet == 0 || numberOfDataSets == 0)
		{
			return 1.7976931348623157E+308;
		}
		return Math.Sqrt(BackGroundVarianceNormal(variancePoints) / (double)(NumberOfAveragesInEachDataSet * 2 * numberOfDataSets));
	}

	private void AddToVariancePoints(IReadOnlyList<double> ipsiVarianceData, IReadOnlyList<double> contraVarianceData, bool aBuffer)
	{
		int num = (aBuffer ? (2 * numberOfDataSets - 2) : (2 * numberOfDataSets - 1));
		for (int i = 0; i < NumberOfAveragesInEachDataSet * SinglePoints.Length; i++)
		{
			ipsiVariancePoints[num * NumberOfAveragesInEachDataSet * SinglePoints.Length + i] = ipsiVarianceData[i];
			contraVariancePoints[num * NumberOfAveragesInEachDataSet * SinglePoints.Length + i] = contraVarianceData[i];
		}
	}

	private void AddToAverageA(IReadOnlyList<double> ipsiData, IReadOnlyList<double> contraData)
	{
		for (int i = 0; i < ((IReadOnlyCollection<double>)(object)ipsiData).Count; i++)
		{
			sumIpsiAll[i] += ipsiData[i];
			sumIpsiA[i] += ipsiData[i];
			sumContraAll[i] += contraData[i];
			sumContraA[i] += contraData[i];
		}
	}

	private void AddToAverageB(IReadOnlyList<double> ipsiData, IReadOnlyList<double> contraData)
	{
		for (int i = 0; i < ((IReadOnlyCollection<double>)(object)ipsiData).Count; i++)
		{
			sumIpsiAll[i] += ipsiData[i];
			sumIpsiB[i] += ipsiData[i];
			sumContraAll[i] += contraData[i];
			sumContraB[i] += contraData[i];
		}
	}

	private double BackGroundVarianceNormal(double[] variancePoints)
	{
		double num = 0.0;
		double[] array = (double[])(object)new Double[2 * numberOfDataSets * NumberOfAveragesInEachDataSet];
		StatisticsTools statisticsTools = new StatisticsTools();
		int num2 = SinglePoints.Length;
		for (int i = 0; i < num2; i++)
		{
			for (int j = 0; j < 2 * numberOfDataSets; j++)
			{
				int num3 = j * NumberOfAveragesInEachDataSet;
				for (int k = 0; k < NumberOfAveragesInEachDataSet; k++)
				{
					array[k + num3] = variancePoints[k * num2 + num3 * num2 + i];
				}
			}
			num += statisticsTools.Variance(array);
		}
		return num / (double)num2;
	}
}
