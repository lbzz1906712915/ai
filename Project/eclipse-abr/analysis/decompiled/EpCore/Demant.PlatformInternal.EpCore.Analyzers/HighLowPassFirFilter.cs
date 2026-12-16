using System;
using System.Collections.Generic;
using System.Linq;
using System.Runtime.CompilerServices;
using Demant.PlatformInternal.EpCore.Data;
using Demant.PlatformInternal.Interface.HardwareControl.Abr;
using MathNet.Filtering.Butterworth;
using MathNet.Filtering.IIR;

namespace Demant.PlatformInternal.EpCore.Analyzers;

internal class HighLowPassFirFilter : Object, IHighLowPassFilter, IAnalyzer
{
	private const double PassBandRipple = 0.3;

	private const double StopBandAttenuation = 3.0;

	private readonly double passFrequencyUnitsHp;

	private readonly double stopFrequencyUnitsHp;

	private readonly double passFrequencyUnitsLp;

	private readonly double stopFrequencyUnitsLp;

	private List<OnlineIirFilter> lowPassFilters = new List<OnlineIirFilter>();

	private List<OnlineIirFilter> highPassFilters = new List<OnlineIirFilter>();

	public HighLowPassFirFilter(double highPassFrequency, double lowPassFrequency, double sampleRate)
	{
		//IL_004a: Unknown result type (might be due to invalid IL or missing references)
		if (Math.Max(highPassFrequency, lowPassFrequency) >= sampleRate / 2.0)
		{
			throw new ArgumentOutOfRangeException(String.Format("The stopBandFrequency must be lower than the Nyquist frequency ({0})", (object)(sampleRate / 2.0)));
		}
		int num = 2;
		passFrequencyUnitsHp = Math.Min((double)(2 * num) * highPassFrequency / sampleRate, 1.0);
		stopFrequencyUnitsHp = 2.0 * highPassFrequency / sampleRate;
		double num2 = 0.5;
		passFrequencyUnitsLp = Math.Min(2.0 * num2 * lowPassFrequency / sampleRate, 1.0);
		stopFrequencyUnitsLp = 2.0 * lowPassFrequency / sampleRate;
	}

	public AnalyzerData Process(AnalyzerData analyzerData)
	{
		//IL_00ac: Unknown result type (might be due to invalid IL or missing references)
		//IL_00b2: Unknown result type (might be due to invalid IL or missing references)
		//IL_00b8: Unknown result type (might be due to invalid IL or missing references)
		//IL_00be: Unknown result type (might be due to invalid IL or missing references)
		//IL_00c4: Unknown result type (might be due to invalid IL or missing references)
		//IL_00ca: Unknown result type (might be due to invalid IL or missing references)
		//IL_00d3: Unknown result type (might be due to invalid IL or missing references)
		//IL_00d9: Unknown result type (might be due to invalid IL or missing references)
		//IL_00dd: Unknown result type (might be due to invalid IL or missing references)
		//IL_00e3: Unknown result type (might be due to invalid IL or missing references)
		//IL_00ff: Unknown result type (might be due to invalid IL or missing references)
		//IL_0105: Unknown result type (might be due to invalid IL or missing references)
		int num = analyzerData.RawEegDatas.Length;
		if (highPassFilters.Count != num || lowPassFilters.Count != num)
		{
			highPassFilters = Enumerable.ToList<OnlineIirFilter>(Enumerable.Select<EegData, OnlineIirFilter>((IEnumerable<EegData>)(object)analyzerData.RawEegDatas, (Func<EegData, OnlineIirFilter>)([CompilerGenerated] (EegData _) => CreateFilter(isHighFrequency: true))));
			lowPassFilters = Enumerable.ToList<OnlineIirFilter>(Enumerable.Select<EegData, OnlineIirFilter>((IEnumerable<EegData>)(object)analyzerData.RawEegDatas, (Func<EegData, OnlineIirFilter>)([CompilerGenerated] (EegData _) => CreateFilter(isHighFrequency: false))));
		}
		EegData[] array = new EegData[num];
		for (int i = 0; i < num; i++)
		{
			EegData eegData = analyzerData.RawEegDatas[i];
			int num2 = i;
			double[] data = lowPassFilters[i].ProcessSamples(highPassFilters[i].ProcessSamples(eegData.Data));
			array[num2] = new EegData(eegData, default(Nullable<ulong>), data);
		}
		return new AnalyzerData(null, array);
	}

	public void Reset()
	{
		//IL_0006: Unknown result type (might be due to invalid IL or missing references)
		//IL_000b: Unknown result type (might be due to invalid IL or missing references)
		//IL_0039: Unknown result type (might be due to invalid IL or missing references)
		//IL_003e: Unknown result type (might be due to invalid IL or missing references)
		Enumerator<OnlineIirFilter> enumerator = highPassFilters.GetEnumerator();
		try
		{
			while (enumerator.MoveNext())
			{
				enumerator.Current.Reset();
			}
		}
		finally
		{
			((IDisposable)enumerator).Dispose();
		}
		enumerator = lowPassFilters.GetEnumerator();
		try
		{
			while (enumerator.MoveNext())
			{
				enumerator.Current.Reset();
			}
		}
		finally
		{
			((IDisposable)enumerator).Dispose();
		}
	}

	private OnlineIirFilter CreateFilter(bool isHighFrequency)
	{
		//IL_0046: Unknown result type (might be due to invalid IL or missing references)
		//IL_0021: Unknown result type (might be due to invalid IL or missing references)
		//IL_004b: Unknown result type (might be due to invalid IL or missing references)
		//IL_004c: Unknown result type (might be due to invalid IL or missing references)
		//IL_0052: Unknown result type (might be due to invalid IL or missing references)
		ValueTuple<double[], double[]> val = (isHighFrequency ? MathNet.Filtering.Butterworth.IirCoefficients.HighPass(stopFrequencyUnitsHp, passFrequencyUnitsHp, 0.3, 3.0) : MathNet.Filtering.Butterworth.IirCoefficients.LowPass(passFrequencyUnitsLp, stopFrequencyUnitsLp, 0.3, 3.0));
		return new OnlineIirFilter(Enumerable.ToArray<double>(Enumerable.Concat<double>((IEnumerable<double>)(object)val.Item1, (IEnumerable<double>)(object)val.Item2)));
	}
}
