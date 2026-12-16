using System;
using System.Runtime.CompilerServices;
using Demant.Interface.Hardware.Ep.Data;
using Demant.Interface.Hardware.Ep.Definitions;
using Demant.PlatformInternal.Interface.HardwareControl.Abr;

namespace Demant.PlatformInternal.EpCore.Data;

public class AnalyzerData : Object
{
	[field: CompilerGenerated]
	public EegData[] RawEegDatas
	{
		[CompilerGenerated]
		get;
	}

	[field: CompilerGenerated]
	public BufferPart ABuffer
	{
		[CompilerGenerated]
		get;
	}

	[field: CompilerGenerated]
	public BufferPart BBuffer
	{
		[CompilerGenerated]
		get;
	}

	[field: CompilerGenerated]
	public Nullable<RejectionReason> RejectionReason
	{
		[CompilerGenerated]
		get;
	}

	[field: CompilerGenerated]
	public SweepCounts SweepCounts
	{
		[CompilerGenerated]
		get;
	}

	[field: CompilerGenerated]
	public bool IsRejected
	{
		[CompilerGenerated]
		get;
	}

	[field: CompilerGenerated]
	public double[] Correlation
	{
		[CompilerGenerated]
		get;
	}

	[field: CompilerGenerated]
	public SinglePointsData SinglePointsData
	{
		[CompilerGenerated]
		get;
	}

	[field: CompilerGenerated]
	public AverageData[] AverageDatas
	{
		[CompilerGenerated]
		get;
	}

	[field: CompilerGenerated]
	public QualityMeasure[] QualityMeasures
	{
		[CompilerGenerated]
		get;
	}

	public AnalyzerData(EegData[] rawEegDatas, Nullable<RejectionReason> rejectionReason)
		: this(null, rawEegDatas, null, null, rejectionReason)
	{
	}//IL_0005: Unknown result type (might be due to invalid IL or missing references)


	public AnalyzerData(AnalyzerData previous, EegData[] rawEegDatas = null, BufferPart aBuffer = null, BufferPart bBuffer = null, Nullable<RejectionReason> rejectionReason = default(Nullable<RejectionReason>), SinglePointsData singlePointsData = null, AverageData[] averageDatas = null, double[] correlations = null, SweepCounts sweepCounts = null, QualityMeasure[] qualityMeasures = null)
	{
		//IL_004d: Unknown result type (might be due to invalid IL or missing references)
		//IL_004f: Unknown result type (might be due to invalid IL or missing references)
		//IL_006f: Unknown result type (might be due to invalid IL or missing references)
		//IL_0070: Unknown result type (might be due to invalid IL or missing references)
		//IL_0077: Unknown result type (might be due to invalid IL or missing references)
		//IL_007c: Unknown result type (might be due to invalid IL or missing references)
		//IL_0068: Unknown result type (might be due to invalid IL or missing references)
		//IL_005e: Unknown result type (might be due to invalid IL or missing references)
		//IL_0064: Unknown result type (might be due to invalid IL or missing references)
		RawEegDatas = rawEegDatas ?? previous?.RawEegDatas;
		ABuffer = aBuffer ?? previous?.ABuffer;
		BBuffer = bBuffer ?? previous?.BBuffer;
		Nullable<RejectionReason> val = rejectionReason;
		RejectionReason = (val.HasValue ? val : (previous?.RejectionReason ?? default(Nullable<RejectionReason>)));
		val = RejectionReason;
		RejectionReason rejectionReason2 = Demant.Interface.Hardware.Ep.Definitions.RejectionReason.Accepted;
		IsRejected = !((val.GetValueOrDefault() == rejectionReason2) & val.HasValue);
		SinglePointsData = singlePointsData ?? previous?.SinglePointsData;
		AverageDatas = averageDatas ?? previous?.AverageDatas;
		Correlation = correlations ?? previous?.Correlation;
		SweepCounts = sweepCounts ?? previous?.SweepCounts;
		QualityMeasures = qualityMeasures ?? previous?.QualityMeasures;
	}

	public AnalyzerData SetSinglePointData(SinglePointsData singlePointsData)
	{
		//IL_0008: Unknown result type (might be due to invalid IL or missing references)
		//IL_000e: Unknown result type (might be due to invalid IL or missing references)
		return new AnalyzerData(this, null, null, null, default(Nullable<RejectionReason>), singlePointsData);
	}

	public AnalyzerData SetAverageData(AverageData[] averageDatas)
	{
		//IL_0008: Unknown result type (might be due to invalid IL or missing references)
		//IL_000e: Unknown result type (might be due to invalid IL or missing references)
		return new AnalyzerData(this, null, null, null, default(Nullable<RejectionReason>), null, averageDatas);
	}

	public AnalyzerData SetCorrelation(double[] correlations)
	{
		//IL_0008: Unknown result type (might be due to invalid IL or missing references)
		//IL_000e: Unknown result type (might be due to invalid IL or missing references)
		return new AnalyzerData(this, null, null, null, default(Nullable<RejectionReason>), null, null, correlations);
	}

	public AnalyzerData SetABuffer(BufferPart datas)
	{
		//IL_0006: Unknown result type (might be due to invalid IL or missing references)
		//IL_000c: Unknown result type (might be due to invalid IL or missing references)
		return new AnalyzerData(this, null, datas);
	}

	public AnalyzerData SetBBuffer(BufferPart datas)
	{
		//IL_0006: Unknown result type (might be due to invalid IL or missing references)
		//IL_000c: Unknown result type (might be due to invalid IL or missing references)
		return new AnalyzerData(this, null, null, datas);
	}

	public AnalyzerData SetRejectedReason(RejectionReason rejectionReason)
	{
		//IL_0005: Unknown result type (might be due to invalid IL or missing references)
		return new AnalyzerData(this, null, null, null, new Nullable<RejectionReason>(rejectionReason));
	}

	public AnalyzerData SetSweepCounts(SweepCounts sweepCounts)
	{
		//IL_0008: Unknown result type (might be due to invalid IL or missing references)
		//IL_000e: Unknown result type (might be due to invalid IL or missing references)
		return new AnalyzerData(this, null, null, null, default(Nullable<RejectionReason>), null, null, null, sweepCounts);
	}

	public AnalyzerData SetQualityMeasure(QualityMeasure[] qualityMeasures)
	{
		//IL_0008: Unknown result type (might be due to invalid IL or missing references)
		//IL_000e: Unknown result type (might be due to invalid IL or missing references)
		return new AnalyzerData(this, null, null, null, default(Nullable<RejectionReason>), null, null, null, null, qualityMeasures);
	}
}
