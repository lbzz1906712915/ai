using System;
using System.Runtime.CompilerServices;

namespace Demant.PlatformInternal.EpCore.Data;

public class SinglePointsData : Object
{
	[field: CompilerGenerated]
	public double[][] ABufferSinglePoints
	{
		[CompilerGenerated]
		get;
	}

	[field: CompilerGenerated]
	public double[][] BBufferSinglePoints
	{
		[CompilerGenerated]
		get;
	}

	public SinglePointsData(double[][] aBufferSinglePoints, double[][] bBufferSinglePoints)
	{
		ABufferSinglePoints = aBufferSinglePoints;
		BBufferSinglePoints = bBufferSinglePoints;
	}
}
