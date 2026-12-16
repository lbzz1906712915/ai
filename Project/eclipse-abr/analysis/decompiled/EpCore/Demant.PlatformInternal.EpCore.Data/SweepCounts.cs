using System;
using System.Runtime.CompilerServices;

namespace Demant.PlatformInternal.EpCore.Data;

public class SweepCounts : Object
{
	[field: CompilerGenerated]
	public int Total
	{
		[CompilerGenerated]
		get;
	}

	[field: CompilerGenerated]
	public int Accepted
	{
		[CompilerGenerated]
		get;
	}

	[field: CompilerGenerated]
	public int Rejected
	{
		[CompilerGenerated]
		get;
	}

	public SweepCounts(int total, int accepted, int rejected)
	{
		Total = total;
		Accepted = accepted;
		Rejected = rejected;
	}
}
