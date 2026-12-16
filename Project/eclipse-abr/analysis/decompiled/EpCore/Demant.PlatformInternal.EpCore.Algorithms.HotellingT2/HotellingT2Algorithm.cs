using System;
using System.Collections.Generic;
using System.Linq;
using System.Runtime.CompilerServices;
using System.Threading;
using MathNet.Numerics.Distributions;

namespace Demant.PlatformInternal.EpCore.Algorithms.HotellingT2;

public class HotellingT2Algorithm : Object
{
	[CompilerGenerated]
	private sealed class _003C_003Ec__DisplayClass15_0 : Object
	{
		public double n;

		public int l;

		internal double _003CReCalculateToFStatistics_003Eb__0(double d)
		{
			return d * (n - (double)l) / (double)l / (n - 1.0);
		}
	}

	private readonly List<double[]> abrEpochs = new List<double[]>();

	private readonly HotellingT2Settings hotellingT2Settings;

	private HotellingT2Statistics hotellingT2Statistics;

	private readonly CGSTValues hotellingT2CGSTValues;

	private int runs;

	private int numberOfEpochs;

	private readonly double numberOfEpochsForEachStage;

	private readonly double numberOfEpochsForHT2Calculation;

	private readonly List<double> bootstrappingValuesAsFStatistics = new List<double>();

	private double sumOfLogPValues;

	private readonly HotellingT2BootstrappingFrequencyDomain bootstrappingFrequency;

	[CompilerGenerated]
	private Action<HotellingT2Result> m_NewPValue;

	[field: CompilerGenerated]
	public double CalculationTime
	{
		[CompilerGenerated]
		get;
		[CompilerGenerated]
		private set;
	}

	public event Action<HotellingT2Result> NewPValue
	{
		[CompilerGenerated]
		add
		{
			Action<HotellingT2Result> val = this.m_NewPValue;
			Action<HotellingT2Result> val2;
			do
			{
				val2 = val;
				Action<HotellingT2Result> val3 = (Action<HotellingT2Result>)(object)Delegate.Combine((Delegate)(object)val2, (Delegate)(object)value);
				val = Interlocked.CompareExchange<Action<HotellingT2Result>>(ref this.m_NewPValue, val3, val2);
			}
			while (val != val2);
		}
		[CompilerGenerated]
		remove
		{
			Action<HotellingT2Result> val = this.m_NewPValue;
			Action<HotellingT2Result> val2;
			do
			{
				val2 = val;
				Action<HotellingT2Result> val3 = (Action<HotellingT2Result>)(object)Delegate.Remove((Delegate)(object)val2, (Delegate)(object)value);
				val = Interlocked.CompareExchange<Action<HotellingT2Result>>(ref this.m_NewPValue, val3, val2);
			}
			while (val != val2);
		}
	}

	public HotellingT2Algorithm(HotellingT2Settings settings)
	{
		hotellingT2Settings = settings;
		hotellingT2Statistics = new HotellingT2Statistics(hotellingT2Settings);
		hotellingT2CGSTValues = new CGSTValues(settings.AlphaValue, settings.NumberOfCgstStages);
		bootstrappingFrequency = new HotellingT2BootstrappingFrequencyDomain(hotellingT2Settings);
		numberOfEpochsForEachStage = (double)settings.MaxNumberOfEpochs / (double)settings.NumberOfCgstStages;
		numberOfEpochsForHT2Calculation = hotellingT2Settings.NumberOfEpochForEachStatisticalTest;
		runs = 0;
		numberOfEpochs = 0;
		sumOfLogPValues = 0.0;
	}

	public void AddEpoch(double[] epoch)
	{
		lock (abrEpochs)
		{
			abrEpochs.Add(epoch);
			numberOfEpochs++;
			if ((double)numberOfEpochs >= numberOfEpochsForHT2Calculation * (double)(runs + 1))
			{
				List<double[]> epochs = Enumerable.ToList<double[]>((IEnumerable<double[]>)(object)abrEpochs);
				CalculateStatistics(epochs, numberOfEpochs);
				abrEpochs.Clear();
			}
		}
	}

	private void CalculateStatistics(List<double[]> epochs, int numberOfMeasuredEpochs)
	{
		//IL_0000: Unknown result type (might be due to invalid IL or missing references)
		//IL_0005: Unknown result type (might be due to invalid IL or missing references)
		//IL_00ae: Unknown result type (might be due to invalid IL or missing references)
		//IL_00b3: Unknown result type (might be due to invalid IL or missing references)
		//IL_00b4: Unknown result type (might be due to invalid IL or missing references)
		//IL_00b9: Unknown result type (might be due to invalid IL or missing references)
		DateTime now = DateTime.Now;
		runs++;
		double num = CalculateH2Statistics(epochs);
		double[] array = (double[])((hotellingT2Settings.Bootstrap != Bootstrap.FrequencyDomain) ? ((System.Array)new Double[0]) : ((System.Array)bootstrappingFrequency.CalculateDistribution(epochs)));
		double[] bootstrappingDistribution = array;
		IEnumerable<double> val = ReCalculateToFStatistics((IEnumerable<double>)(object)bootstrappingDistribution);
		CalculatePValueFromFDistribution(num);
		int num2 = 189;
		int numberOfExtractedFeatures = hotellingT2Settings.NumberOfExtractedFeatures;
		_ = num * (double)(num2 - numberOfExtractedFeatures) / (double)numberOfExtractedFeatures / (double)(num2 - 1);
		bootstrappingValuesAsFStatistics.AddRange(val);
		if (numberOfMeasuredEpochs % (int)numberOfEpochsForEachStage == 0)
		{
			CalculateStagesStatistics(num, numberOfMeasuredEpochs);
			hotellingT2Statistics = new HotellingT2Statistics(hotellingT2Settings);
		}
		TimeSpan val2 = DateTime.Now - now;
		CalculationTime = ((TimeSpan)(ref val2)).TotalMilliseconds;
	}

	private void CalculateStagesStatistics(double ht2, int numberOfMeasuredEpochs)
	{
		double num = numberOfEpochsForEachStage;
		int numberOfExtractedFeatures = hotellingT2Settings.NumberOfExtractedFeatures;
		double num2 = hotellingT2CGSTValues.EfficacyValue((int)((double)numberOfMeasuredEpochs / numberOfEpochsForEachStage));
		double num3 = hotellingT2CGSTValues.FutilityValue((int)((double)numberOfMeasuredEpochs / numberOfEpochsForEachStage));
		double testValue = ht2 * (num - (double)numberOfExtractedFeatures) / (double)numberOfExtractedFeatures / (num - 1.0);
		double num4 = ((hotellingT2Settings.Bootstrap == Bootstrap.None) ? CalculatePValueFromFDistribution(ht2) : PValueCalculator.CalculatePValue(testValue, bootstrappingValuesAsFStatistics.ToArray()));
		sumOfLogPValues -= 2.0 * Math.Log(num4);
		HotellingT2CGSTResult hotellingT2CGSTResult = HotellingT2CGSTResult.Ambiguous;
		if (sumOfLogPValues >= num2)
		{
			hotellingT2CGSTResult = HotellingT2CGSTResult.Efficacy;
		}
		else if (sumOfLogPValues <= num3)
		{
			hotellingT2CGSTResult = HotellingT2CGSTResult.Futility;
		}
		HotellingT2Result hotellingT2Result = new HotellingT2Result(ht2, sumOfLogPValues, hotellingT2CGSTResult, numberOfMeasuredEpochs, num2, num3);
		this.NewPValue?.Invoke(hotellingT2Result);
	}

	private IEnumerable<double> ReCalculateToFStatistics(IEnumerable<double> bootstrappingDistribution)
	{
		_003C_003Ec__DisplayClass15_0 CS_0024_003C_003E8__locals0 = new _003C_003Ec__DisplayClass15_0();
		double[] array = (bootstrappingDistribution as double[]) ?? Enumerable.ToArray<double>(bootstrappingDistribution);
		if (!Enumerable.Any<double>((IEnumerable<double>)(object)array))
		{
			return (IEnumerable<double>)(object)new Double[0];
		}
		CS_0024_003C_003E8__locals0.n = numberOfEpochsForHT2Calculation;
		CS_0024_003C_003E8__locals0.l = hotellingT2Settings.NumberOfExtractedFeatures;
		return (IEnumerable<double>)(object)Enumerable.ToArray<double>(Enumerable.Select<double, double>((IEnumerable<double>)(object)array, (Func<double, double>)((double d) => d * (CS_0024_003C_003E8__locals0.n - (double)CS_0024_003C_003E8__locals0.l) / (double)CS_0024_003C_003E8__locals0.l / (CS_0024_003C_003E8__locals0.n - 1.0))));
	}

	private double CalculatePValueFromFDistribution(double ht2)
	{
		int num = abrEpochs.Count * runs;
		int numberOfExtractedFeatures = hotellingT2Settings.NumberOfExtractedFeatures;
		if (numberOfExtractedFeatures >= num)
		{
			return 1.0;
		}
		double x = (double)(num - numberOfExtractedFeatures) / (double)(numberOfExtractedFeatures * (num - 1)) * ht2;
		FisherSnedecor fisherSnedecor = new FisherSnedecor(numberOfExtractedFeatures, num - numberOfExtractedFeatures);
		return 1.0 - fisherSnedecor.CumulativeDistribution(x);
	}

	private double CalculateH2Statistics(List<double[]> epochs)
	{
		return hotellingT2Statistics.CalculateHT2(epochs);
	}
}
