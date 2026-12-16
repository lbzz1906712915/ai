using System;
using System.Collections.Generic;
using System.Linq;
using System.Runtime.CompilerServices;
using Demant.Interface.Hardware.Assr.Definitions;
using Demant.Interface.Hardware.Ep.Data;
using Demant.Interface.Hardware.Ep.Definitions;
using Demant.Interface.Hardware.Ep.Settings;
using Demant.PlatformInternal.EpCore.Algorithms.Fmpi;
using Demant.PlatformInternal.EpCore.Analyzers;
using Demant.PlatformInternal.EpCore.Data;

namespace Demant.PlatformInternal.EpCore.AveragingMethods;

internal class FmpiAverage : Object, IAverageMethod, IAnalyzer
{
	[CompilerGenerated]
	private sealed class _003C_003Ec__DisplayClass7_0 : Object
	{
		public AnalyzerData analyzerData;

		public ValueTuple<QualityMeasure, double[]>[] resultA;

		public ValueTuple<QualityMeasure, double[]>[] resultB;

		internal ValueTuple<QualityMeasure, double[]> _003CProcess_003Eb__0(FmpISingleChannelDetector detector, int i)
		{
			//IL_0018: Unknown result type (might be due to invalid IL or missing references)
			return detector.AddEpoch(analyzerData.ABuffer.EegDatas[i].DataRecordingFilter);
		}

		internal ValueTuple<QualityMeasure, double[]> _003CProcess_003Eb__1(FmpISingleChannelDetector detector, int i)
		{
			//IL_0018: Unknown result type (might be due to invalid IL or missing references)
			return detector.AddEpoch(analyzerData.BBuffer.EegDatas[i].DataRecordingFilter);
		}

		internal ValueTuple<QualityMeasure, double[]> _003CProcess_003Eb__2(FmpISingleChannelDetector detector, int i)
		{
			//IL_0018: Unknown result type (might be due to invalid IL or missing references)
			return detector.AddEpoch(analyzerData.ABuffer.EegDatas[i].DataRecordingFilter);
		}

		internal ValueTuple<QualityMeasure, double[]> _003CProcess_003Eb__3(FmpISingleChannelDetector detector, int i)
		{
			//IL_0018: Unknown result type (might be due to invalid IL or missing references)
			return detector.AddEpoch(analyzerData.BBuffer.EegDatas[i].DataRecordingFilter);
		}

		internal AverageData _003CProcess_003Eb__4(ValueTuple<QualityMeasure, double[]> r, int i)
		{
			//IL_0000: Unknown result type (might be due to invalid IL or missing references)
			return new AverageData(r.Item2, resultA[i].Item2, resultB[i].Item2);
		}
	}

	private readonly AnalyzerSettings settings = new AnalyzerSettings(450, 100, 2, AverageType.Fmpi, new RegionOfInterest(50, 300), 500, PassCriteria.Pass95Pct);

	private FmpISingleChannelDetector[] fmpiSingleChannelDetectors;

	private FmpISingleChannelDetector[] fmpiSingleChannelABuffer;

	private FmpISingleChannelDetector[] fmpiSingleChannelBBuffer;

	private readonly int numberOfBlocks;

	private readonly int blockSize;

	public FmpiAverage(AnalyzerSettings settings)
	{
		this.settings = settings;
		numberOfBlocks = settings.NumberOfBlocks;
		blockSize = settings.BlockSize;
	}

	public AnalyzerData Process(AnalyzerData analyzerData)
	{
		_003C_003Ec__DisplayClass7_0 CS_0024_003C_003E8__locals0 = new _003C_003Ec__DisplayClass7_0();
		CS_0024_003C_003E8__locals0.analyzerData = analyzerData;
		if (fmpiSingleChannelDetectors == null || !Enumerable.Any<FmpISingleChannelDetector>((IEnumerable<FmpISingleChannelDetector>)(object)fmpiSingleChannelDetectors))
		{
			fmpiSingleChannelDetectors = new FmpISingleChannelDetector[CS_0024_003C_003E8__locals0.analyzerData.ABuffer.EegDatas.Length];
			fmpiSingleChannelABuffer = new FmpISingleChannelDetector[CS_0024_003C_003E8__locals0.analyzerData.ABuffer.EegDatas.Length];
			fmpiSingleChannelBBuffer = new FmpISingleChannelDetector[CS_0024_003C_003E8__locals0.analyzerData.ABuffer.EegDatas.Length];
			for (int j = 0; j < fmpiSingleChannelDetectors.Length; j++)
			{
				fmpiSingleChannelDetectors[j] = new FmpISingleChannelDetector(CS_0024_003C_003E8__locals0.analyzerData.ABuffer.EegDatas[0].Data.Length, numberOfBlocks, blockSize, settings.RegionOfInterest, settings.PassCriteria);
				fmpiSingleChannelABuffer[j] = new FmpISingleChannelDetector(CS_0024_003C_003E8__locals0.analyzerData.ABuffer.EegDatas[0].Data.Length, numberOfBlocks, blockSize / 2, settings.RegionOfInterest, settings.PassCriteria);
				fmpiSingleChannelBBuffer[j] = new FmpISingleChannelDetector(CS_0024_003C_003E8__locals0.analyzerData.ABuffer.EegDatas[0].Data.Length, numberOfBlocks, blockSize / 2, settings.RegionOfInterest, settings.PassCriteria);
			}
		}
		CS_0024_003C_003E8__locals0.resultA = Enumerable.ToArray<ValueTuple<QualityMeasure, double[]>>(Enumerable.Select<FmpISingleChannelDetector, ValueTuple<QualityMeasure, double[]>>((IEnumerable<FmpISingleChannelDetector>)(object)fmpiSingleChannelABuffer, (Func<FmpISingleChannelDetector, int, ValueTuple<QualityMeasure, double[]>>)((FmpISingleChannelDetector detector, int i) => detector.AddEpoch(CS_0024_003C_003E8__locals0.analyzerData.ABuffer.EegDatas[i].DataRecordingFilter))));
		CS_0024_003C_003E8__locals0.resultB = Enumerable.ToArray<ValueTuple<QualityMeasure, double[]>>(Enumerable.Select<FmpISingleChannelDetector, ValueTuple<QualityMeasure, double[]>>((IEnumerable<FmpISingleChannelDetector>)(object)fmpiSingleChannelBBuffer, (Func<FmpISingleChannelDetector, int, ValueTuple<QualityMeasure, double[]>>)((FmpISingleChannelDetector detector, int i) => detector.AddEpoch(CS_0024_003C_003E8__locals0.analyzerData.BBuffer.EegDatas[i].DataRecordingFilter))));
		Enumerable.ToArray<ValueTuple<QualityMeasure, double[]>>(Enumerable.Select<FmpISingleChannelDetector, ValueTuple<QualityMeasure, double[]>>((IEnumerable<FmpISingleChannelDetector>)(object)fmpiSingleChannelDetectors, (Func<FmpISingleChannelDetector, int, ValueTuple<QualityMeasure, double[]>>)((FmpISingleChannelDetector detector, int i) => detector.AddEpoch(CS_0024_003C_003E8__locals0.analyzerData.ABuffer.EegDatas[i].DataRecordingFilter))));
		ValueTuple<QualityMeasure, double[]>[] array = Enumerable.ToArray<ValueTuple<QualityMeasure, double[]>>(Enumerable.Select<FmpISingleChannelDetector, ValueTuple<QualityMeasure, double[]>>((IEnumerable<FmpISingleChannelDetector>)(object)fmpiSingleChannelDetectors, (Func<FmpISingleChannelDetector, int, ValueTuple<QualityMeasure, double[]>>)((FmpISingleChannelDetector detector, int i) => detector.AddEpoch(CS_0024_003C_003E8__locals0.analyzerData.BBuffer.EegDatas[i].DataRecordingFilter))));
		return CS_0024_003C_003E8__locals0.analyzerData.SetAverageData(Enumerable.ToArray<AverageData>(Enumerable.Select<ValueTuple<QualityMeasure, double[]>, AverageData>((IEnumerable<ValueTuple<QualityMeasure, double[]>>)(object)array, (Func<ValueTuple<QualityMeasure, double[]>, int, AverageData>)((ValueTuple<QualityMeasure, double[]> r, int i) => new AverageData(r.Item2, CS_0024_003C_003E8__locals0.resultA[i].Item2, CS_0024_003C_003E8__locals0.resultB[i].Item2)))));
	}

	public void Reset()
	{
	}
}
