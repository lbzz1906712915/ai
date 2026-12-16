using System;
using System.Runtime.CompilerServices;

namespace Demant.Interface.Hardware.Ep.Settings;

public class RegionOfInterest : Object
{
	[field: CompilerGenerated]
	public int StartIndex
	{
		[CompilerGenerated]
		get;
	}

	[field: CompilerGenerated]
	public int EndIndex
	{
		[CompilerGenerated]
		get;
	}

	public int Length => EndIndex - StartIndex + 1;

	public RegionOfInterest(int startIndex, int endIndex)
	{
		StartIndex = startIndex;
		EndIndex = endIndex;
	}
}
You are not using the latest version of the tool, please update.
Latest version is '11.3.0.10298' (yours is '8.2.0.7535-95108c96')
