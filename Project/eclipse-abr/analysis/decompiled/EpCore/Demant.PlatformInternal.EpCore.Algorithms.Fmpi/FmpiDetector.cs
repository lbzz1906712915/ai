using System;
using System.Collections.Generic;
using System.Linq;
using System.Runtime.CompilerServices;
using Demant.Interface.Hardware.Ep.Data;
using Demant.PlatformInternal.EpCore.Analyzers;
using Demant.PlatformInternal.EpCore.Data;

namespace Demant.PlatformInternal.EpCore.Algorithms.Fmpi;

internal class FmpiDetector : Object, IDetectorAlgorithm, IAnalyzer
{
	[CompilerGenerated]
	private sealed class _003C_003Ec__DisplayClass5_0 : Object
	{
		public AnalyzerData analyzerData;

		internal ValueTuple<QualityMeasure, double[]> _003CProcess_003Eb__0(FmpISingleChannelDetector detector, int i)
		{
			//IL_0018: Unknown result type (might be due to invalid IL or missing references)
			return detector.AddEpoch(analyzerData.ABuffer.EegDatas[i].DataDetectorFilter);
		}

		internal ValueTuple<QualityMeasure, double[]> _003CProcess_003Eb__1(FmpISingleChannelDetector detector, int i)
		{
			//IL_0018: Unknown result type (might be due to invalid IL or missing references)
			return detector.AddEpoch(analyzerData.BBuffer.EegDatas[i].DataDetectorFilter);
		}
	}

	private readonly AnalyzerSettings settings;

	private FmpISingleChannelDetector[] fmpISingleChannelDetectors;

	private readonly int numberOfBlocks;

	private readonly int blockSize;

	public FmpiDetector(AnalyzerSettings settings)
	{
		this.settings = settings;
		numberOfBlocks = settings.NumberOfBlocks;
		blockSize = settings.BlockSize;
	}

	public AnalyzerData Process(AnalyzerData analyzerData)
	{
		_003C_003Ec__DisplayClass5_0 CS_0024_003C_003E8__locals0 = new _003C_003Ec__DisplayClass5_0();
		CS_0024_003C_003E8__locals0.analyzerData = analyzerData;
		if (fmpISingleChannelDetectors == null || !Enumerable.Any<FmpISingleChannelDetector>((IEnumerable<FmpISingleChannelDetector>)(object)fmpISingleChannelDetectors))
		{
			fmpISingleChannelDetectors = new FmpISingleChannelDetector[CS_0024_003C_003E8__locals0.analyzerData.ABuffer.EegDatas.Length];
			for (int j = 0; j < fmpISingleChannelDetectors.Length; j++)
			{
				fmpISingleChannelDetectors[j] = new FmpISingleChannelDetector(CS_0024_003C_003E8__locals0.analyzerData.ABuffer.IpsiData.Data.Length, numberOfBlocks, blockSize, settings.RegionOfInterest, settings.PassCriteria);
			}
		}
		Enumerable.ToArray<ValueTuple<QualityMeasure, double[]>>(Enumerable.Select<FmpISingleChannelDetector, ValueTuple<QualityMeasure, double[]>>((IEnumerable<FmpISingleChannelDetector>)(object)fmpISingleChannelDetectors, (Func<FmpISingleChannelDetector, int, ValueTuple<QualityMeasure, double[]>>)((FmpISingleChannelDetector detector, int i) => detector.AddEpoch(CS_0024_003C_003E8__locals0.analyzerData.ABuffer.EegDatas[i].DataDetectorFilter))));
		ValueTuple<QualityMeasure, double[]>[] array = Enumerable.ToArray<ValueTuple<QualityMeasure, double[]>>(Enumerable.Select<FmpISingleChannelDetector, ValueTuple<QualityMeasure, double[]>>((IEnumerable<FmpISingleChannelDetector>)(object)fmpISingleChannelDetectors, (Func<FmpISingleChannelDetector, int, ValueTuple<QualityMeasure, double[]>>)((FmpISingleChannelDetector detector, int i) => detector.AddEpoch(CS_0024_003C_003E8__locals0.analyzerData.BBuffer.EegDatas[i].DataDetectorFilter))));
		return CS_0024_003C_003E8__locals0.analyzerData.SetQualityMeasure(Enumerable.ToArray<QualityMeasure>(Enumerable.Select<ValueTuple<QualityMeasure, double[]>, QualityMeasure>((IEnumerable<ValueTuple<QualityMeasure, double[]>>)(object)array, (Func<ValueTuple<QualityMeasure, double[]>, QualityMeasure>)((ValueTuple<QualityMeasure, double[]> r) => r.Item1))));
	}

	public void Reset()
	{
	}
}
