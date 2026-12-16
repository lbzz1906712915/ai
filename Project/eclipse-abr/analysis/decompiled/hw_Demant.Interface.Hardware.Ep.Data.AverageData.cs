using System;
using System.Runtime.CompilerServices;

namespace Demant.Interface.Hardware.Ep.Data;

public class AverageData : Object
{
	[field: CompilerGenerated]
	public double[] TotalAverage
	{
		[CompilerGenerated]
		get;
	}

	[field: CompilerGenerated]
	public double[] AverageA
	{
		[CompilerGenerated]
		get;
	}

	[field: CompilerGenerated]
	public double[] AverageB
	{
		[CompilerGenerated]
		get;
	}

	public AverageData(double[] totalAverage, double[] averageA, double[] averageB)
	{
		TotalAverage = totalAverage;
		AverageA = averageA;
		AverageB = averageB;
	}
}
You are not using the latest version of the tool, please update.
Latest version is '11.3.0.10298' (yours is '8.2.0.7535-95108c96')
