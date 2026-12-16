using System;
using System.Runtime.CompilerServices;
using Demant.Interface.Hardware.Ep.Data;
using Demant.PlatformInternal.EpCore.Data;

namespace Demant.PlatformInternal.EpCore.Factories;

public class Response : Object
{
	[field: CompilerGenerated]
	public SweepCounts SweepCounts
	{
		[CompilerGenerated]
		get;
	}

	[field: CompilerGenerated]
	public QualityMeasure QualityMeasure
	{
		[CompilerGenerated]
		get;
	}

	[field: CompilerGenerated]
	public AverageData AverageData
	{
		[CompilerGenerated]
		get;
	}

	[field: CompilerGenerated]
	public AverageData ContraAverageData
	{
		[CompilerGenerated]
		get;
	}

	public Response(SweepCounts sweepCounts, AverageData averageData, AverageData contraAverageData, QualityMeasure qualityMeasure)
	{
		SweepCounts = sweepCounts;
		AverageData = averageData;
		ContraAverageData = contraAverageData;
		QualityMeasure = qualityMeasure;
	}
}
