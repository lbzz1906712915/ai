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

public class BayesianAverage : Object, IAverageMethod, IAnalyzer
{
	private readonly double[] tempSumIpsiAll;

	private readonly double[] tempSumIpsiA;

	private readonly double[] tempSumIpsiB;

	private readonly double[] tempSumContraAll;

	private readonly double[] tempSumContraA;

	private readonly double[] tempSumContraB;

	private int numberOfDataSets;

	private int brickCounter;

	private readonly int dataSize;

	private readonly double[] sumOfSignalOverVarianceIpsiAll;

	private readonly double[] sumOfSignalOverVarianceIpsiA;

	private readonly double[] sumOfSignalOverVarianceIpsiB;

	private double sumOfReciprocVariancesIpsi;

	private readonly double[] sumOfSignalOverVarianceContraAll;

	private readonly double[] sumOfSignalOverVarianceContraA;

	private readonly double[] sumOfSignalOverVarianceContraB;

	private double sumOfReciprocVariancesContra;

	private int numberOfBlocks;

	private double[] ipsiVariancePoints;

	private double[] contraVariancePoints;

	private int[] singlePoints;

	private int numberOfBricksInBlock;

	private int numberOfAveragesInEachDataSet;

	public double QualityMeasure => QualityFactor();

	public int[] SinglePoints
	{
		get
		{
			return singlePoints;
		}
		set
		{
			singlePoints = value;
			UpdateVariancePoints();
		}
	}

	[field: CompilerGenerated]
	public List<int> SignalVariancePoints
	{
		[CompilerGenerated]
		get;
		[CompilerGenerated]
		set;
	}

	public int NumberOfAveragesInEachDataSet
	{
		get
		{
			return numberOfAveragesInEachDataSet;
		}
		set
		{
			numberOfAveragesInEachDataSet = value;
			UpdateVariancePoints();
		}
	}

	public AverageType AverageType => AverageType.Bayesian;

	public int NumberOfBricksInBlock
	{
		get
		{
			return numberOfBricksInBlock;
		}
		set
		{
			numberOfBricksInBlock = value;
			UpdateVariancePoints();
		}
	}

	public BayesianAverage(int dataSize)
	{
		this.dataSize = dataSize;
		tempSumIpsiAll = (double[])(object)new Double[this.dataSize];
		tempSumIpsiA = (double[])(object)new Double[this.dataSize];
		tempSumIpsiB = (double[])(object)new Double[this.dataSize];
		tempSumContraAll = (double[])(object)new Double[this.dataSize];
		tempSumContraA = (double[])(object)new Double[this.dataSize];
		tempSumContraB = (double[])(object)new Double[this.dataSize];
		sumOfSignalOverVarianceIpsiAll = (double[])(object)new Double[this.dataSize];
		sumOfSignalOverVarianceIpsiA = (double[])(object)new Double[this.dataSize];
		sumOfSignalOverVarianceIpsiB = (double[])(object)new Double[this.dataSize];
		sumOfSignalOverVarianceContraAll = (double[])(object)new Double[this.dataSize];
		sumOfSignalOverVarianceContraA = (double[])(object)new Double[this.dataSize];
		sumOfSignalOverVarianceContraB = (double[])(object)new Double[this.dataSize];
		numberOfBricksInBlock = 10;
		numberOfAveragesInEachDataSet = 1;
		Int32[] array = new Int32[8];
		RuntimeHelpers.InitializeArray((Array)(object)array, (RuntimeFieldHandle)/*OpCode not supported: LdMemberToken*/);
		singlePoints = (int[])(object)array;
		UpdateVariancePoints();
		List<int> obj = new List<int>();
		obj.Add(0);
		obj.Add(dataSize / 4);
		obj.Add(dataSize / 2);
		obj.Add(3 * dataSize / 4);
		obj.Add(dataSize - 1);
		SignalVariancePoints = obj;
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
		brickCounter++;
		numberOfDataSets++;
		AddToAverageA((IReadOnlyList<double>)(object)data, (IReadOnlyList<double>)(object)data2);
		AddToVariancePoints((IReadOnlyList<double>)(object)ipsiVarianceData, (IReadOnlyList<double>)(object)contraVarianceData);
		brickCounter++;
		numberOfDataSets++;
		ipsiVarianceData = singlePointsData.BBufferSinglePoints[0];
		contraVarianceData = singlePointsData.BBufferSinglePoints[1];
		AddToAverageB((IReadOnlyList<double>)(object)data3, (IReadOnlyList<double>)(object)data4);
		AddToVariancePoints((IReadOnlyList<double>)(object)ipsiVarianceData, (IReadOnlyList<double>)(object)contraVarianceData);
		if (brickCounter != NumberOfBricksInBlock)
		{
			return null;
		}
		brickCounter = 0;
		CalculateNewBayesianBlock();
		double[] totalAverage = Enumerable.ToArray<double>(Enumerable.Select<double, double>((IEnumerable<double>)(object)sumOfSignalOverVarianceIpsiAll, (Func<double, double>)([CompilerGenerated] (double d) => d / sumOfReciprocVariancesIpsi)));
		double[] averageA = Enumerable.ToArray<double>(Enumerable.Select<double, double>((IEnumerable<double>)(object)sumOfSignalOverVarianceIpsiA, (Func<double, double>)([CompilerGenerated] (double d) => 2.0 * d / sumOfReciprocVariancesIpsi)));
		double[] averageB = Enumerable.ToArray<double>(Enumerable.Select<double, double>((IEnumerable<double>)(object)sumOfSignalOverVarianceIpsiB, (Func<double, double>)([CompilerGenerated] (double d) => 2.0 * d / sumOfReciprocVariancesIpsi)));
		Enumerable.ToArray<double>(Enumerable.Select<double, double>((IEnumerable<double>)(object)sumOfSignalOverVarianceContraAll, (Func<double, double>)([CompilerGenerated] (double d) => d / sumOfReciprocVariancesContra)));
		Enumerable.ToArray<double>(Enumerable.Select<double, double>((IEnumerable<double>)(object)sumOfSignalOverVarianceContraA, (Func<double, double>)([CompilerGenerated] (double d) => 2.0 * d / sumOfReciprocVariancesContra)));
		Enumerable.ToArray<double>(Enumerable.Select<double, double>((IEnumerable<double>)(object)sumOfSignalOverVarianceContraB, (Func<double, double>)([CompilerGenerated] (double d) => 2.0 * d / sumOfReciprocVariancesContra)));
		return analyzerData.SetAverageData(new AverageData[1]
		{
			new AverageData(totalAverage, averageA, averageB)
		});
	}

	private void CalculateNewBayesianBlock()
	{
		double num = 0.0;
		double num2 = 0.0;
		double[] array = (double[])(object)new Double[NumberOfBricksInBlock * NumberOfAveragesInEachDataSet];
		double[] array2 = (double[])(object)new Double[NumberOfBricksInBlock * NumberOfAveragesInEachDataSet];
		StatisticsTools statisticsTools = new StatisticsTools();
		int num3 = SinglePoints.Length;
		for (int i = 0; i < num3; i++)
		{
			for (int j = 0; j < NumberOfBricksInBlock; j++)
			{
				for (int k = 0; k < NumberOfAveragesInEachDataSet; k++)
				{
					array[k + j * NumberOfAveragesInEachDataSet] = ipsiVariancePoints[k * num3 + j * NumberOfAveragesInEachDataSet * num3 + i];
					array2[k + j * NumberOfAveragesInEachDataSet] = contraVariancePoints[k * num3 + j * NumberOfAveragesInEachDataSet * num3 + i];
				}
			}
			num += statisticsTools.Variance(array);
			num2 += statisticsTools.Variance(array2);
		}
		num /= (double)num3;
		num2 /= (double)num3;
		for (int l = 0; l < dataSize; l++)
		{
			sumOfSignalOverVarianceIpsiAll[l] += tempSumIpsiAll[l] / (double)NumberOfBricksInBlock / num;
			sumOfSignalOverVarianceIpsiA[l] += tempSumIpsiA[l] / (double)NumberOfBricksInBlock / num;
			sumOfSignalOverVarianceIpsiB[l] += tempSumIpsiB[l] / (double)NumberOfBricksInBlock / num;
			sumOfSignalOverVarianceContraAll[l] += tempSumContraAll[l] / (double)NumberOfBricksInBlock / num2;
			sumOfSignalOverVarianceContraA[l] += tempSumContraA[l] / (double)NumberOfBricksInBlock / num2;
			sumOfSignalOverVarianceContraB[l] += tempSumContraB[l] / (double)NumberOfBricksInBlock / num2;
		}
		ResetTempData();
		sumOfReciprocVariancesIpsi += 1.0 / num;
		sumOfReciprocVariancesContra += 1.0 / num2;
		numberOfBlocks++;
	}

	public void Reset()
	{
		Array.Clear((Array)(object)tempSumIpsiAll, 0, dataSize);
		Array.Clear((Array)(object)tempSumIpsiA, 0, dataSize);
		Array.Clear((Array)(object)tempSumIpsiB, 0, dataSize);
		Array.Clear((Array)(object)tempSumContraAll, 0, dataSize);
		Array.Clear((Array)(object)tempSumContraA, 0, dataSize);
		Array.Clear((Array)(object)tempSumContraB, 0, dataSize);
		numberOfDataSets = 0;
	}

	private void ResetTempData()
	{
		Array.Clear((Array)(object)tempSumIpsiAll, 0, dataSize);
		Array.Clear((Array)(object)tempSumIpsiA, 0, dataSize);
		Array.Clear((Array)(object)tempSumIpsiB, 0, dataSize);
		Array.Clear((Array)(object)tempSumContraAll, 0, dataSize);
		Array.Clear((Array)(object)tempSumContraA, 0, dataSize);
		Array.Clear((Array)(object)tempSumContraB, 0, dataSize);
	}

	public double BackgroundNoise(double sumOfReciprocVariances)
	{
		return Math.Sqrt((double)numberOfBlocks / sumOfReciprocVariances / (double)(NumberOfAveragesInEachDataSet * numberOfDataSets));
	}

	private void AddToVariancePoints(IReadOnlyList<double> ipsiVarianceData, IReadOnlyList<double> contraVarianceData)
	{
		int num = NumberOfAveragesInEachDataSet * SinglePoints.Length;
		for (int i = 0; i < num; i++)
		{
			int num2 = (brickCounter - 1) * num;
			ipsiVariancePoints[num2 + i] = ipsiVarianceData[i];
			contraVariancePoints[num2 + i] = contraVarianceData[i];
		}
	}

	private void AddToAverageA(IReadOnlyList<double> ipsiData, IReadOnlyList<double> contraData)
	{
		for (int i = 0; i < ((IReadOnlyCollection<double>)(object)ipsiData).Count; i++)
		{
			tempSumIpsiAll[i] += ipsiData[i];
			tempSumContraAll[i] += contraData[i];
			tempSumIpsiA[i] += ipsiData[i];
			tempSumContraA[i] += contraData[i];
		}
	}

	private void AddToAverageB(IReadOnlyList<double> ipsiData, IReadOnlyList<double> contraData)
	{
		for (int i = 0; i < ((IReadOnlyCollection<double>)(object)ipsiData).Count; i++)
		{
			tempSumIpsiAll[i] += ipsiData[i];
			tempSumContraAll[i] += contraData[i];
			tempSumIpsiB[i] += ipsiData[i];
			tempSumContraB[i] += contraData[i];
		}
	}

	public double QualityFactor()
	{
		StatisticsTools statisticsTools = new StatisticsTools();
		double num = (double)numberOfBlocks / sumOfReciprocVariancesIpsi;
		double[] array = Enumerable.ToArray<double>(Enumerable.Select<double, double>((IEnumerable<double>)(object)sumOfSignalOverVarianceIpsiA, (Func<double, double>)([CompilerGenerated] (double d) => d / sumOfReciprocVariancesIpsi)));
		double[] array2 = (double[])(object)new Double[SignalVariancePoints.Count];
		for (int i = 0; i < SignalVariancePoints.Count; i++)
		{
			array2[i] = array[SignalVariancePoints[i]];
		}
		double num2 = statisticsTools.Variance(array2);
		return (double)(NumberOfAveragesInEachDataSet * numberOfDataSets) * num2 / num;
	}

	private void UpdateVariancePoints()
	{
		ipsiVariancePoints = (double[])(object)new Double[SinglePoints.Length * numberOfAveragesInEachDataSet * numberOfBricksInBlock];
		contraVariancePoints = (double[])(object)new Double[SinglePoints.Length * numberOfAveragesInEachDataSet * numberOfBricksInBlock];
	}
}
