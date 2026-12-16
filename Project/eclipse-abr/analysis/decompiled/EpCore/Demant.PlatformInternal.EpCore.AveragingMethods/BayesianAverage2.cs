using System;
using System.Collections.Generic;
using System.Linq;
using System.Runtime.CompilerServices;
using Demant.PlatformInternal.EpCore.Analyzers;
using Demant.PlatformInternal.EpCore.Data;

namespace Demant.PlatformInternal.EpCore.AveragingMethods;

public class BayesianAverage2 : Object, IAverageMethod, IAnalyzer
{
	private double[][] allBuffers;

	private double[][] aBuffers;

	private double[][] bBuffers;

	private double[][] sumOfSignalOverVarianceAll;

	private double[][] sumOfSignalOverVarianceA;

	private double[][] sumOfSignalOverVarianceB;

	private double[] sumOfWeights;

	private int numberOfDataSets;

	private int brickCounter;

	private readonly int dataSize;

	public BayesianAverage2(int dataSize)
	{
		this.dataSize = dataSize;
	}

	public AnalyzerData Process(AnalyzerData analyzerData)
	{
		if (allBuffers == null || !Enumerable.Any<double[]>((IEnumerable<double[]>)(object)allBuffers))
		{
			Initialize(analyzerData.RawEegDatas.Length);
		}
		return analyzerData;
	}

	public void Reset()
	{
		//IL_0000: Unknown result type (might be due to invalid IL or missing references)
		throw new NotImplementedException();
	}

	private void Initialize(int channels)
	{
		allBuffers = new double[channels][];
		allBuffers = Enumerable.ToArray<double[]>(Enumerable.Select<double[], double[]>((IEnumerable<double[]>)(object)allBuffers, (Func<double[], double[]>)([CompilerGenerated] (double[] _) => (double[])(object)new Double[dataSize])));
		aBuffers = new double[channels][];
		aBuffers = Enumerable.ToArray<double[]>(Enumerable.Select<double[], double[]>((IEnumerable<double[]>)(object)aBuffers, (Func<double[], double[]>)([CompilerGenerated] (double[] _) => (double[])(object)new Double[dataSize])));
		bBuffers = new double[channels][];
		bBuffers = Enumerable.ToArray<double[]>(Enumerable.Select<double[], double[]>((IEnumerable<double[]>)(object)bBuffers, (Func<double[], double[]>)([CompilerGenerated] (double[] _) => (double[])(object)new Double[dataSize])));
		sumOfSignalOverVarianceAll = new double[channels][];
		sumOfSignalOverVarianceAll = Enumerable.ToArray<double[]>(Enumerable.Select<double[], double[]>((IEnumerable<double[]>)(object)sumOfSignalOverVarianceAll, (Func<double[], double[]>)([CompilerGenerated] (double[] _) => (double[])(object)new Double[dataSize])));
		sumOfSignalOverVarianceA = new double[channels][];
		sumOfSignalOverVarianceA = Enumerable.ToArray<double[]>(Enumerable.Select<double[], double[]>((IEnumerable<double[]>)(object)sumOfSignalOverVarianceA, (Func<double[], double[]>)([CompilerGenerated] (double[] _) => (double[])(object)new Double[dataSize])));
		sumOfSignalOverVarianceB = new double[channels][];
		sumOfSignalOverVarianceB = Enumerable.ToArray<double[]>(Enumerable.Select<double[], double[]>((IEnumerable<double[]>)(object)sumOfSignalOverVarianceB, (Func<double[], double[]>)([CompilerGenerated] (double[] _) => (double[])(object)new Double[dataSize])));
	}
}
