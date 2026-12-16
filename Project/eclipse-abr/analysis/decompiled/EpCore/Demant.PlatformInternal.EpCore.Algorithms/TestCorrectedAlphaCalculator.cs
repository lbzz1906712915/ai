using System;

namespace Demant.PlatformInternal.EpCore.Algorithms;

internal static class TestCorrectedAlphaCalculator : Object
{
	public static double GetCorrectedAlpha(double passRate, double iterations)
	{
		return 1.0 - Math.Pow(passRate, 1.0 / iterations);
	}
}
