using System;
using System.Collections.Generic;
using System.Linq;

namespace Demant.PlatformInternal.EpCore.Algorithms.HotellingT2;

internal static class PValueCalculator : Object
{
	public static double CalculatePValue(double testValue, double[] bootstrappedValues)
	{
		if (!Enumerable.Any<double>((IEnumerable<double>)(object)bootstrappedValues))
		{
			return 1.0;
		}
		Array.Sort<double>(bootstrappedValues);
		int num = Array.BinarySearch<double>(bootstrappedValues, testValue);
		if (num >= 0)
		{
			return 1.0 - (double)num / (double)bootstrappedValues.Length;
		}
		num = ~num + 1;
		if (num >= bootstrappedValues.Length)
		{
			return 1.0 / (double)bootstrappedValues.Length;
		}
		return 1.0 - (double)num / (double)bootstrappedValues.Length;
	}

	public static double CalculateTestValue(double pValue, double[] bootstrappedValues)
	{
		if (!Enumerable.Any<double>((IEnumerable<double>)(object)bootstrappedValues))
		{
			return 0.0;
		}
		Array.Sort<double>(bootstrappedValues);
		int num = (int)((double)Enumerable.Count<double>((IEnumerable<double>)(object)bootstrappedValues) * (1.0 - pValue));
		return bootstrappedValues[num];
	}
}
