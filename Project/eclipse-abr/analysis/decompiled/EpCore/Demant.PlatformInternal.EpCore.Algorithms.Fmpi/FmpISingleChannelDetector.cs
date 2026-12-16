using System;
using System.Collections.Generic;
using System.Linq;
using System.Runtime.CompilerServices;
using Demant.Interface.Hardware.Assr.Definitions;
using Demant.Interface.Hardware.Ep.Data;
using Demant.Interface.Hardware.Ep.Settings;
using MathNet.Numerics.Distributions;
using MathNet.Numerics.Statistics;

namespace Demant.PlatformInternal.EpCore.Algorithms.Fmpi;

internal class FmpISingleChannelDetector : Object
{
	[CompilerGenerated]
	private sealed class _003C_003Ec__DisplayClass20_0 : Object
	{
		public double mean;

		public double previousWeights;

		public double[] psd;

		public double weight;

		public double totalWeight;

		internal double _003CCalculateNumeratorDof_003Eb__0(double d)
		{
			return d - mean;
		}

		internal double _003CCalculateNumeratorDof_003Eb__1(double d, int i)
		{
			return (d * previousWeights + psd[i] * weight) / totalWeight;
		}
	}

	[CompilerGenerated]
	private sealed class _003C_003Ec__DisplayClass23_0 : Object
	{
		public double previousWeights;

		public double[] epoch;

		public double weight;

		public double totalWeight;

		internal double _003CCalculateAverage_003Eb__0(double d, int i)
		{
			return d * previousWeights + epoch[i] * weight;
		}

		internal double _003CCalculateAverage_003Eb__1(double d)
		{
			return d / totalWeight;
		}
	}

	private const int LongVecFactor = 1;

	private readonly object lockObject = (object)new Object();

	private readonly DofCalculator dofCalculator = new DofCalculator();

	private readonly List<double> weights = new List<double>();

	private readonly List<double[]> currentBlock = new List<double[]>();

	private readonly int startIndex;

	private readonly int endIndex;

	private double[] numeratorPsd;

	private double[] currentAverage;

	private bool hasPassed;

	private double iterationCorrectedAlpha;

	private readonly int numberOfBlocks;

	private readonly int epochsInBlock;

	private readonly PassCriteria passCriteria;

	private QualityMeasure lastQualityMeasure;

	private double dofDenominator;

	private readonly double passCriteriaValue;

	[field: CompilerGenerated]
	public double DofNumerator
	{
		[CompilerGenerated]
		get;
		[CompilerGenerated]
		private set;
	}

	public FmpISingleChannelDetector(int dataLength, int numberOfBlocks, int epochsInBlock, RegionOfInterest regionOfInterest, PassCriteria passCriteria)
	{
		//IL_0001: Unknown result type (might be due to invalid IL or missing references)
		//IL_000b: Expected O, but got Unknown
		this.numberOfBlocks = numberOfBlocks;
		this.epochsInBlock = epochsInBlock;
		this.passCriteria = passCriteria;
		startIndex = regionOfInterest.StartIndex;
		endIndex = regionOfInterest.EndIndex;
		numeratorPsd = Enumerable.ToArray<double>(Enumerable.Repeat<double>(0.0, dataLength / 2 + 1));
		currentAverage = Enumerable.ToArray<double>(Enumerable.Repeat<double>(0.0, dataLength));
		hasPassed = false;
		passCriteriaValue = passCriteria.PassRate();
		iterationCorrectedAlpha = TestCorrectedAlphaCalculator.GetCorrectedAlpha(passCriteriaValue, numberOfBlocks);
		lastQualityMeasure = QualityMeasure.Default;
	}

	public ValueTuple<QualityMeasure, double[]> AddEpoch(double[] epoch)
	{
		//IL_0081: Unknown result type (might be due to invalid IL or missing references)
		lock (lockObject)
		{
			currentBlock.Add(epoch);
			if (currentBlock.Count >= epochsInBlock)
			{
				List<double[]> val = Enumerable.ToList<double[]>((IEnumerable<double[]>)(object)currentBlock);
				currentBlock.Clear();
				lastQualityMeasure = Enumerable.Last<QualityMeasure>((IEnumerable<QualityMeasure>)(object)Enumerable.ToArray<QualityMeasure>(Enumerable.Select<double[], QualityMeasure>((IEnumerable<double[]>)(object)val, (Func<double[], QualityMeasure>)CalculateDetectorResult)));
			}
		}
		return new ValueTuple<QualityMeasure, double[]>(lastQualityMeasure, currentAverage);
	}

	private QualityMeasure CalculateDetectorResult(double[] epoch)
	{
		//IL_0044: Unknown result type (might be due to invalid IL or missing references)
		//IL_0049: Unknown result type (might be due to invalid IL or missing references)
		double num = CalculateWeight(epoch);
		weights.Add(num);
		currentAverage = CalculateAverage(epoch, num);
		double residualNoise = Math.Sqrt(1.0 / Enumerable.Sum((IEnumerable<double>)(object)weights));
		ValueTuple<double, double> val = CalculateFValueAndSnr((IEnumerable<double>)(object)currentAverage, residualNoise);
		double item = val.Item1;
		double item2 = val.Item2;
		DofNumerator = CalculateNumeratorDof(epoch, num) * (double)(endIndex - startIndex) / (double)epoch.Length;
		dofDenominator = dofCalculator.DofFromPsdOrWeights(weights.ToArray()) * DofNumerator;
		double num2;
		try
		{
			num2 = FisherSnedecor.InvCDF(DofNumerator, dofDenominator, 1.0 - iterationCorrectedAlpha);
		}
		catch (Object)
		{
			num2 = 500.0;
		}
		double num3 = item / num2;
		if (num3 >= 1.0 && weights.Count % epochsInBlock == 0)
		{
			hasPassed = true;
		}
		return new QualityMeasure(pValue: PValueCorrection.GetCorrection(item, DofNumerator, dofDenominator, passCriteriaValue, iterationCorrectedAlpha), testValue: num3, fValue: item, criticalFValue: num2, hasPassed: hasPassed, snr: item2, residualNoise: residualNoise, dofNumerator: DofNumerator, dofDenominator: dofDenominator, passCriteria: passCriteria, maximumStatisticalTests: numberOfBlocks);
	}

	private double CalculateNumeratorDof(double[] epoch, double weight)
	{
		_003C_003Ec__DisplayClass20_0 CS_0024_003C_003E8__locals0 = new _003C_003Ec__DisplayClass20_0();
		CS_0024_003C_003E8__locals0.weight = weight;
		CS_0024_003C_003E8__locals0.mean = Enumerable.Average((IEnumerable<double>)(object)epoch);
		double[] averagedLongEpoch = Enumerable.ToArray<double>(Enumerable.Select<double, double>((IEnumerable<double>)(object)epoch, (Func<double, double>)((double d) => d - CS_0024_003C_003E8__locals0.mean)));
		CS_0024_003C_003E8__locals0.totalWeight = Enumerable.Sum((IEnumerable<double>)(object)weights);
		CS_0024_003C_003E8__locals0.previousWeights = CS_0024_003C_003E8__locals0.totalWeight - CS_0024_003C_003E8__locals0.weight;
		CS_0024_003C_003E8__locals0.psd = dofCalculator.CalculateNumeratorPsd(averagedLongEpoch);
		numeratorPsd = Enumerable.ToArray<double>(Enumerable.Select<double, double>((IEnumerable<double>)(object)numeratorPsd, (Func<double, int, double>)((double d, int i) => (d * CS_0024_003C_003E8__locals0.previousWeights + CS_0024_003C_003E8__locals0.psd[i] * CS_0024_003C_003E8__locals0.weight) / CS_0024_003C_003E8__locals0.totalWeight)));
		return Math.Min(dofCalculator.DofFromPsdOrWeights(numeratorPsd), (double)epoch.Length);
	}

	private ValueTuple<double, double> CalculateFValueAndSnr(IEnumerable<double> average, double residualNoise)
	{
		//IL_0050: Unknown result type (might be due to invalid IL or missing references)
		double num = Statistics.Variance(Enumerable.Take<double>(Enumerable.Skip<double>(average, startIndex), endIndex - startIndex + 1)) / Math.Pow(residualNoise, 2.0);
		double num2 = Math.Max(num - 1.0, 0.0);
		return new ValueTuple<double, double>(num, num2);
	}

	private static double CalculateWeight(double[] epoch)
	{
		return 1.0 / Statistics.Variance((IEnumerable<double>)(object)epoch);
	}

	private double[] CalculateAverage(double[] epoch, double weight)
	{
		_003C_003Ec__DisplayClass23_0 CS_0024_003C_003E8__locals0 = new _003C_003Ec__DisplayClass23_0();
		CS_0024_003C_003E8__locals0.epoch = epoch;
		CS_0024_003C_003E8__locals0.weight = weight;
		CS_0024_003C_003E8__locals0.totalWeight = Enumerable.Sum((IEnumerable<double>)(object)weights);
		CS_0024_003C_003E8__locals0.previousWeights = CS_0024_003C_003E8__locals0.totalWeight - CS_0024_003C_003E8__locals0.weight;
		return Enumerable.ToArray<double>(Enumerable.Select<double, double>(Enumerable.Select<double, double>((IEnumerable<double>)(object)currentAverage, (Func<double, int, double>)((double d, int i) => d * CS_0024_003C_003E8__locals0.previousWeights + CS_0024_003C_003E8__locals0.epoch[i] * CS_0024_003C_003E8__locals0.weight)), (Func<double, double>)((double d) => d / CS_0024_003C_003E8__locals0.totalWeight)));
	}
}
