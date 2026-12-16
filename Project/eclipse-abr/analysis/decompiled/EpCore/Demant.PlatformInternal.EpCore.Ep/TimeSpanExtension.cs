using System;

namespace Demant.PlatformInternal.EpCore.Ep;

public static class TimeSpanExtension : Object
{
	public static double Weeks(this TimeSpan time)
	{
		return ((TimeSpan)(ref time)).TotalSeconds / 604800.0;
	}
}
