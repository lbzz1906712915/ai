using System;
using System.Collections.Generic;
using System.Linq;
using System.Runtime.CompilerServices;
using Demant.Interface.Hardware.Ep.Data;
using Demant.Interface.Hardware.Ep.Definitions;
using Demant.PlatformInternal.EpCore.Analyzers;
using Demant.PlatformInternal.EpCore.Data;

namespace Demant.PlatformInternal.EpCore.AveragingMethods;

internal class GenericNormalAverage : Object, IAverageMethod, IAnalyzer
{
	[CompilerGenerated]
	private sealed class _003C_003Ec__DisplayClass6_0 : Object
	{
		public AnalyzerData analyzerData;

		public double[][] totalAverage;

		public double[][] aAverage;

		public double[][] bAverage;

		internal double[] _003CProcess_003Eb__0(GenericAverage a, int i)
		{
			return a.CalculateAverage(analyzerData.ABuffer.EegDatas[i].DataRecordingFilter);
		}

		internal double[] _003CProcess_003Eb__1(GenericAverage a, int i)
		{
			return a.CalculateAverage(analyzerData.BBuffer.EegDatas[i].DataRecordingFilter);
		}

		internal double[] _003CProcess_003Eb__2(GenericAverage a, int i)
		{
			return a.CalculateAverage(analyzerData.ABuffer.EegDatas[i].DataRecordingFilter);
		}

		internal double[] _003CProcess_003Eb__3(GenericAverage a, int i)
		{
			return a.CalculateAverage(analyzerData.BBuffer.EegDatas[i].DataRecordingFilter);
		}

		internal double _003CProcess_003Eb__4(GenericBackgroundNoise b, int i)
		{
			return b.CalculateBackgroundNoise(analyzerData.ABuffer.EegDatas[i].DataRecordingFilter);
		}

		internal double _003CProcess_003Eb__5(GenericBackgroundNoise b, int i)
		{
			return b.CalculateBackgroundNoise(analyzerData.BBuffer.EegDatas[i].DataRecordingFilter);
		}

		internal AverageData _003CProcess_003Eb__6(AverageData _, int i)
		{
			return new AverageData(totalAverage[i], aAverage[i], bAverage[i]);
		}
	}

	private readonly int dataSize;

	private List<GenericAverage> averageAll;

	private List<GenericAverage> averageA;

	private List<GenericAverage> averageB;

	private List<GenericBackgroundNoise> backgroundNoiseCalculator;

	public AverageType AverageType => AverageType.Normal;

	public GenericNormalAverage(int dataSize)
	{
		this.dataSize = dataSize;
	}

	public AnalyzerData Process(AnalyzerData analyzerData)
	{
		_003C_003Ec__DisplayClass6_0 CS_0024_003C_003E8__locals0 = new _003C_003Ec__DisplayClass6_0();
		CS_0024_003C_003E8__locals0.analyzerData = analyzerData;
		int num = CS_0024_003C_003E8__locals0.analyzerData.ABuffer.EegDatas.Length;
		if (averageAll == null || averageA == null || averageB == null || averageAll.Count != num || averageA.Count != num || averageB.Count != num)
		{
			averageAll = new List<GenericAverage>();
			averageA = new List<GenericAverage>();
			averageB = new List<GenericAverage>();
			backgroundNoiseCalculator = new List<GenericBackgroundNoise>();
			for (int j = 0; j < num; j++)
			{
				averageAll.Add(new GenericAverage(dataSize));
				averageA.Add(new GenericAverage(dataSize));
				averageB.Add(new GenericAverage(dataSize));
				backgroundNoiseCalculator.Add(new GenericBackgroundNoise(dataSize));
			}
		}
		Enumerable.ToArray<double[]>(Enumerable.Select<GenericAverage, double[]>((IEnumerable<GenericAverage>)(object)averageAll, (Func<GenericAverage, int, double[]>)((GenericAverage a, int i) => a.CalculateAverage(CS_0024_003C_003E8__locals0.analyzerData.ABuffer.EegDatas[i].DataRecordingFilter))));
		CS_0024_003C_003E8__locals0.totalAverage = Enumerable.ToArray<double[]>(Enumerable.Select<GenericAverage, double[]>((IEnumerable<GenericAverage>)(object)averageAll, (Func<GenericAverage, int, double[]>)((GenericAverage a, int i) => a.CalculateAverage(CS_0024_003C_003E8__locals0.analyzerData.BBuffer.EegDatas[i].DataRecordingFilter))));
		CS_0024_003C_003E8__locals0.aAverage = Enumerable.ToArray<double[]>(Enumerable.Select<GenericAverage, double[]>((IEnumerable<GenericAverage>)(object)averageA, (Func<GenericAverage, int, double[]>)((GenericAverage a, int i) => a.CalculateAverage(CS_0024_003C_003E8__locals0.analyzerData.ABuffer.EegDatas[i].DataRecordingFilter))));
		CS_0024_003C_003E8__locals0.bAverage = Enumerable.ToArray<double[]>(Enumerable.Select<GenericAverage, double[]>((IEnumerable<GenericAverage>)(object)averageB, (Func<GenericAverage, int, double[]>)((GenericAverage a, int i) => a.CalculateAverage(CS_0024_003C_003E8__locals0.analyzerData.BBuffer.EegDatas[i].DataRecordingFilter))));
		Enumerable.ToArray<double>(Enumerable.Select<GenericBackgroundNoise, double>((IEnumerable<GenericBackgroundNoise>)(object)backgroundNoiseCalculator, (Func<GenericBackgroundNoise, int, double>)((GenericBackgroundNoise b, int i) => b.CalculateBackgroundNoise(CS_0024_003C_003E8__locals0.analyzerData.ABuffer.EegDatas[i].DataRecordingFilter))));
		Enumerable.ToArray<double>(Enumerable.Select<GenericBackgroundNoise, double>((IEnumerable<GenericBackgroundNoise>)(object)backgroundNoiseCalculator, (Func<GenericBackgroundNoise, int, double>)((GenericBackgroundNoise b, int i) => b.CalculateBackgroundNoise(CS_0024_003C_003E8__locals0.analyzerData.BBuffer.EegDatas[i].DataRecordingFilter))));
		AverageData[] array = new AverageData[num];
		array = Enumerable.ToArray<AverageData>(Enumerable.Select<AverageData, AverageData>((IEnumerable<AverageData>)(object)array, (Func<AverageData, int, AverageData>)((AverageData _, int i) => new AverageData(CS_0024_003C_003E8__locals0.totalAverage[i], CS_0024_003C_003E8__locals0.aAverage[i], CS_0024_003C_003E8__locals0.bAverage[i]))));
		return CS_0024_003C_003E8__locals0.analyzerData.SetAverageData(array);
	}

	public void Reset()
	{
		//IL_000e: Unknown result type (might be due to invalid IL or missing references)
		//IL_0013: Unknown result type (might be due to invalid IL or missing references)
		//IL_0049: Unknown result type (might be due to invalid IL or missing references)
		//IL_004e: Unknown result type (might be due to invalid IL or missing references)
		//IL_0084: Unknown result type (might be due to invalid IL or missing references)
		//IL_0089: Unknown result type (might be due to invalid IL or missing references)
		//IL_00bf: Unknown result type (might be due to invalid IL or missing references)
		//IL_00c4: Unknown result type (might be due to invalid IL or missing references)
		if (averageAll != null)
		{
			Enumerator<GenericAverage> enumerator = averageAll.GetEnumerator();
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
		if (averageA != null)
		{
			Enumerator<GenericAverage> enumerator = averageA.GetEnumerator();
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
		if (averageB != null)
		{
			Enumerator<GenericAverage> enumerator = averageB.GetEnumerator();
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
		if (backgroundNoiseCalculator == null)
		{
			return;
		}
		Enumerator<GenericBackgroundNoise> enumerator2 = backgroundNoiseCalculator.GetEnumerator();
		try
		{
			while (enumerator2.MoveNext())
			{
				enumerator2.Current.Reset();
			}
		}
		finally
		{
			((IDisposable)enumerator2).Dispose();
		}
	}
}
