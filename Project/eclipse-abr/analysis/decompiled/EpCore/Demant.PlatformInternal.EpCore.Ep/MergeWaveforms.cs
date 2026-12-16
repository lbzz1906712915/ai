using System;
using System.Collections.Generic;
using System.Linq;
using System.Runtime.CompilerServices;
using Demant.Interface.Hardware.Assr.Definitions;
using Demant.Interface.Hardware.Ep;
using Demant.Interface.Hardware.Ep.Data;
using Demant.Interface.Hardware.Ep.Settings;
using Demant.PlatformInternal.EpCore.Algorithms;
using Demant.PlatformInternal.EpCore.Algorithms.Fmpi;
using MathNet.Numerics.Distributions;
using MathNet.Numerics.Statistics;

namespace Demant.PlatformInternal.EpCore.Ep;

internal class MergeWaveforms : Object, IMergeWaveforms
{
	[CompilerGenerated]
	private sealed class _003C_003Ec__DisplayClass0_0 : Object
	{
		public double nt1;

		public double w1;

		public AverageData average2;

		public double nt2;

		public double w2;

		internal double _003CMergeTwoWaveforms_003Eb__0(double d)
		{
			return d * nt1 * w1;
		}

		internal double _003CMergeTwoWaveforms_003Eb__1(double a, int i)
		{
			return a + average2.TotalAverage[i] * nt2 * w2;
		}

		internal double _003CMergeTwoWaveforms_003Eb__2(double t)
		{
			return t / (nt1 * w1 + nt2 * w2);
		}

		internal double _003CMergeTwoWaveforms_003Eb__3(double d)
		{
			return d * nt1 * w1;
		}

		internal double _003CMergeTwoWaveforms_003Eb__4(double a, int i)
		{
			return a + average2.AverageA[i] * nt2 * w2;
		}

		internal double _003CMergeTwoWaveforms_003Eb__5(double t)
		{
			return t / (nt1 * w1 + nt2 * w2);
		}

		internal double _003CMergeTwoWaveforms_003Eb__6(double d)
		{
			return d * nt1 * w1;
		}

		internal double _003CMergeTwoWaveforms_003Eb__7(double a, int i)
		{
			return a + average2.AverageB[i] * nt2 * w2;
		}

		internal double _003CMergeTwoWaveforms_003Eb__8(double t)
		{
			return t / (nt1 * w1 + nt2 * w2);
		}
	}

	public ValueTuple<AverageData, QualityMeasure> MergeTwoWaveforms(AverageData average1, QualityMeasure qualityMeasure1, AverageData average2, QualityMeasure qualityMeasure2, RegionOfInterest regionOfInterest)
	{
		//IL_02d5: Unknown result type (might be due to invalid IL or missing references)
		//IL_02da: Unknown result type (might be due to invalid IL or missing references)
		//IL_039c: Unknown result type (might be due to invalid IL or missing references)
		_003C_003Ec__DisplayClass0_0 CS_0024_003C_003E8__locals0 = new _003C_003Ec__DisplayClass0_0();
		CS_0024_003C_003E8__locals0.average2 = average2;
		CS_0024_003C_003E8__locals0.nt1 = qualityMeasure1.DofDenominator / qualityMeasure1.DofNumerator;
		CS_0024_003C_003E8__locals0.nt2 = qualityMeasure2.DofDenominator / qualityMeasure2.DofNumerator;
		double num = CS_0024_003C_003E8__locals0.nt1 * Math.Pow(qualityMeasure1.ResidualNoise, 2.0);
		double num2 = CS_0024_003C_003E8__locals0.nt2 * Math.Pow(qualityMeasure2.ResidualNoise, 2.0);
		CS_0024_003C_003E8__locals0.w1 = 1.0 / num;
		CS_0024_003C_003E8__locals0.w2 = 1.0 / num2;
		double residualNoise = Math.Sqrt(1.0 / (CS_0024_003C_003E8__locals0.nt1 / num + CS_0024_003C_003E8__locals0.nt2 / num2));
		double num3 = qualityMeasure1.DofDenominator + qualityMeasure2.DofDenominator;
		double[] array = Enumerable.ToArray<double>(Enumerable.Select<double, double>(Enumerable.Select<double, double>(Enumerable.Select<double, double>((IEnumerable<double>)(object)average1.TotalAverage, (Func<double, double>)((double d) => d * CS_0024_003C_003E8__locals0.nt1 * CS_0024_003C_003E8__locals0.w1)), (Func<double, int, double>)((double a, int i) => a + CS_0024_003C_003E8__locals0.average2.TotalAverage[i] * CS_0024_003C_003E8__locals0.nt2 * CS_0024_003C_003E8__locals0.w2)), (Func<double, double>)((double t) => t / (CS_0024_003C_003E8__locals0.nt1 * CS_0024_003C_003E8__locals0.w1 + CS_0024_003C_003E8__locals0.nt2 * CS_0024_003C_003E8__locals0.w2))));
		double[] averageA = Enumerable.ToArray<double>(Enumerable.Select<double, double>(Enumerable.Select<double, double>(Enumerable.Select<double, double>((IEnumerable<double>)(object)average1.AverageA, (Func<double, double>)((double d) => d * CS_0024_003C_003E8__locals0.nt1 * CS_0024_003C_003E8__locals0.w1)), (Func<double, int, double>)((double a, int i) => a + CS_0024_003C_003E8__locals0.average2.AverageA[i] * CS_0024_003C_003E8__locals0.nt2 * CS_0024_003C_003E8__locals0.w2)), (Func<double, double>)((double t) => t / (CS_0024_003C_003E8__locals0.nt1 * CS_0024_003C_003E8__locals0.w1 + CS_0024_003C_003E8__locals0.nt2 * CS_0024_003C_003E8__locals0.w2))));
		double[] averageB = Enumerable.ToArray<double>(Enumerable.Select<double, double>(Enumerable.Select<double, double>(Enumerable.Select<double, double>((IEnumerable<double>)(object)average1.AverageB, (Func<double, double>)((double d) => d * CS_0024_003C_003E8__locals0.nt1 * CS_0024_003C_003E8__locals0.w1)), (Func<double, int, double>)((double a, int i) => a + CS_0024_003C_003E8__locals0.average2.AverageB[i] * CS_0024_003C_003E8__locals0.nt2 * CS_0024_003C_003E8__locals0.w2)), (Func<double, double>)((double t) => t / (CS_0024_003C_003E8__locals0.nt1 * CS_0024_003C_003E8__locals0.w1 + CS_0024_003C_003E8__locals0.nt2 * CS_0024_003C_003E8__locals0.w2))));
		double num4 = (CS_0024_003C_003E8__locals0.nt1 * CS_0024_003C_003E8__locals0.w1 * qualityMeasure1.DofNumerator + CS_0024_003C_003E8__locals0.nt2 * CS_0024_003C_003E8__locals0.w2 * qualityMeasure2.DofNumerator) / (CS_0024_003C_003E8__locals0.nt1 * CS_0024_003C_003E8__locals0.w1 + CS_0024_003C_003E8__locals0.nt2 * CS_0024_003C_003E8__locals0.w2);
		int startIndex = regionOfInterest.StartIndex;
		int endIndex = regionOfInterest.EndIndex;
		double num5 = Variance(average1.TotalAverage, startIndex, endIndex);
		double num6 = Variance(CS_0024_003C_003E8__locals0.average2.TotalAverage, startIndex, endIndex);
		double num7 = qualityMeasure1.FValue * Math.Pow(qualityMeasure1.ResidualNoise, 2.0);
		double num8 = qualityMeasure2.FValue * Math.Pow(qualityMeasure2.ResidualNoise, 2.0);
		double num9 = (CS_0024_003C_003E8__locals0.nt1 * CS_0024_003C_003E8__locals0.w1 * num7 + CS_0024_003C_003E8__locals0.nt2 * CS_0024_003C_003E8__locals0.w2 * num8) / (CS_0024_003C_003E8__locals0.nt1 * CS_0024_003C_003E8__locals0.w1 + CS_0024_003C_003E8__locals0.nt2 * CS_0024_003C_003E8__locals0.w2);
		double ratio = (CS_0024_003C_003E8__locals0.nt1 * CS_0024_003C_003E8__locals0.w1 * num5 + CS_0024_003C_003E8__locals0.nt2 * CS_0024_003C_003E8__locals0.w2 * num6) / (CS_0024_003C_003E8__locals0.nt1 * CS_0024_003C_003E8__locals0.w1 + CS_0024_003C_003E8__locals0.nt2 * CS_0024_003C_003E8__locals0.w2) / num9;
		ValueTuple<double, double> val = CalculateFValueAndSnr(array, residualNoise, regionOfInterest.StartIndex, regionOfInterest.EndIndex, ratio);
		double item = val.Item1;
		double item2 = val.Item2;
		int num10 = Math.Max(qualityMeasure1.MaximumStatisticalTests, qualityMeasure2.MaximumStatisticalTests);
		double num11;
		double pValue;
		try
		{
			double passRate = qualityMeasure1.PassCriteria.PassRate();
			double correctedAlpha = TestCorrectedAlphaCalculator.GetCorrectedAlpha(passRate, num10);
			num11 = FisherSnedecor.InvCDF(num4, num3, 1.0 - correctedAlpha);
			pValue = PValueCorrection.GetCorrection(item, num4, num3, passRate, correctedAlpha);
		}
		catch (Object)
		{
			pValue = 0.0;
			num11 = 500.0;
		}
		double num12 = item / num11;
		bool hasPassed = false;
		if (num12 >= 1.0)
		{
			hasPassed = true;
		}
		return new ValueTuple<AverageData, QualityMeasure>(new AverageData(array, averageA, averageB), new QualityMeasure(num12, item, num11, hasPassed, item2, residualNoise, pValue, num4, num3, qualityMeasure1.PassCriteria, num10));
	}

	private ValueTuple<double, double> CalculateFValueAndSnr(double[] average, double residualNoise, int startIndex, int endIndex, double ratio)
	{
		//IL_006e: Unknown result type (might be due to invalid IL or missing references)
		int num = Enumerable.Count<double>((IEnumerable<double>)(object)average);
		double[] array = ((startIndex >= 0 && startIndex < num && endIndex >= 0 && endIndex < num && startIndex <= endIndex) ? Enumerable.ToArray<double>(Enumerable.Take<double>(Enumerable.Skip<double>((IEnumerable<double>)(object)average, startIndex), endIndex - startIndex + 1)) : average);
		double num2 = Statistics.Variance((IEnumerable<double>)(object)array) / Math.Pow(residualNoise, 2.0) / ratio;
		double num3 = Math.Max(num2 - 1.0, 0.0);
		return new ValueTuple<double, double>(num2, num3);
	}

	private double Variance(double[] averageData, int startIndex, int endIndex)
	{
		int num = Enumerable.Count<double>((IEnumerable<double>)(object)averageData);
		double[] array = ((startIndex >= 0 && startIndex < num && endIndex >= 0 && endIndex < num && startIndex <= endIndex) ? Enumerable.ToArray<double>(Enumerable.Take<double>(Enumerable.Skip<double>((IEnumerable<double>)(object)averageData, startIndex), endIndex - startIndex + 1)) : averageData);
		return Statistics.Variance((IEnumerable<double>)(object)array);
	}
}
