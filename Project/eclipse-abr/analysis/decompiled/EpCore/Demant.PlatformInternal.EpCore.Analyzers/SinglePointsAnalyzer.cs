using System;
using System.Collections.Generic;
using System.Linq;
using System.Runtime.CompilerServices;
using Demant.PlatformInternal.EpCore.Data;
using Demant.PlatformInternal.Interface.HardwareControl.Abr;

namespace Demant.PlatformInternal.EpCore.Analyzers;

public class SinglePointsAnalyzer : Object, IAnalyzer
{
	[CompilerGenerated]
	private sealed class _003C_003Ec__DisplayClass6_0 : Object
	{
		public int maxNumberOfSinglePoints;

		internal double[] _003CInitializeBuffers_003Eb__0(double[] _)
		{
			return (double[])(object)new Double[maxNumberOfSinglePoints];
		}

		internal double[] _003CInitializeBuffers_003Eb__1(double[] _)
		{
			return (double[])(object)new Double[maxNumberOfSinglePoints];
		}
	}

	private readonly List<int> singlePointIndexes;

	private int currentNumberOfAverages;

	private const int MaxNumberOfAverages = 1;

	private double[][] aBufferSinglePoints;

	private double[][] bBufferSinglePoints;

	public AnalyzerData Process(AnalyzerData analyzerData)
	{
		if (aBufferSinglePoints == null || bBufferSinglePoints == null)
		{
			InitializeBuffers(analyzerData.ABuffer.EegDatas.Length);
		}
		EegData[] eegDatas = analyzerData.ABuffer.EegDatas;
		EegData[] eegDatas2 = analyzerData.BBuffer.EegDatas;
		int num = currentNumberOfAverages * singlePointIndexes.Count;
		for (int i = 0; i < eegDatas.Length; i++)
		{
			for (int j = 0; j < singlePointIndexes.Count; j++)
			{
				aBufferSinglePoints[i][num + j] = eegDatas[i].Data[singlePointIndexes[j]];
				bBufferSinglePoints[i][num + j] = eegDatas2[i].Data[singlePointIndexes[j]];
			}
		}
		currentNumberOfAverages++;
		if (currentNumberOfAverages < 1)
		{
			return null;
		}
		currentNumberOfAverages = 0;
		return analyzerData.SetSinglePointData(new SinglePointsData(Enumerable.ToArray<double[]>(Enumerable.Select<double[], double[]>((IEnumerable<double[]>)(object)aBufferSinglePoints, (Func<double[], double[]>)((double[] a) => Enumerable.ToArray<double>((IEnumerable<double>)(object)a)))), Enumerable.ToArray<double[]>(Enumerable.Select<double[], double[]>((IEnumerable<double[]>)(object)bBufferSinglePoints, (Func<double[], double[]>)((double[] b) => Enumerable.ToArray<double>((IEnumerable<double>)(object)b))))));
	}

	private void InitializeBuffers(int eegDatasLength)
	{
		_003C_003Ec__DisplayClass6_0 CS_0024_003C_003E8__locals0 = new _003C_003Ec__DisplayClass6_0();
		CS_0024_003C_003E8__locals0.maxNumberOfSinglePoints = singlePointIndexes.Count;
		aBufferSinglePoints = new double[eegDatasLength][];
		aBufferSinglePoints = Enumerable.ToArray<double[]>(Enumerable.Select<double[], double[]>((IEnumerable<double[]>)(object)aBufferSinglePoints, (Func<double[], double[]>)((double[] _) => (double[])(object)new Double[CS_0024_003C_003E8__locals0.maxNumberOfSinglePoints])));
		bBufferSinglePoints = new double[eegDatasLength][];
		bBufferSinglePoints = Enumerable.ToArray<double[]>(Enumerable.Select<double[], double[]>((IEnumerable<double[]>)(object)bBufferSinglePoints, (Func<double[], double[]>)((double[] _) => (double[])(object)new Double[CS_0024_003C_003E8__locals0.maxNumberOfSinglePoints])));
	}

	public void Reset()
	{
		aBufferSinglePoints = null;
		bBufferSinglePoints = null;
	}

	public SinglePointsAnalyzer()
	{
		List<int> obj = new List<int>();
		obj.Add(0);
		obj.Add(1);
		obj.Add(2);
		obj.Add(3);
		obj.Add(4);
		obj.Add(5);
		obj.Add(6);
		obj.Add(7);
		singlePointIndexes = obj;
		((Object)this)._002Ector();
	}
}
