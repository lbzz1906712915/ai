using System;
using System.Collections.Generic;
using System.Linq;
using System.Runtime.CompilerServices;

namespace Demant.PlatformInternal.EpCore.AveragingMethods;

internal class GenericAverage : Object
{
	[CompilerGenerated]
	private sealed class _003C_003Ec__DisplayClass3_0 : Object
	{
		public double scale;

		public double[] newData;

		internal double _003CCalculateAverage_003Eb__0(double d, int i)
		{
			return d * (1.0 - scale) + newData[i] * scale;
		}
	}

	private double[] average;

	private double sumOfWeights;

	public GenericAverage(int dataSize)
	{
		average = Enumerable.ToArray<double>(Enumerable.Repeat<double>(0.0, dataSize));
		sumOfWeights = 0.0;
	}

	public double[] CalculateAverage(double[] newData, double newWeight = 1.0)
	{
		_003C_003Ec__DisplayClass3_0 CS_0024_003C_003E8__locals0 = new _003C_003Ec__DisplayClass3_0();
		CS_0024_003C_003E8__locals0.newData = newData;
		if (average.Length != CS_0024_003C_003E8__locals0.newData.Length)
		{
			average = Enumerable.ToArray<double>(Enumerable.Repeat<double>(0.0, CS_0024_003C_003E8__locals0.newData.Length));
		}
		sumOfWeights += newWeight;
		CS_0024_003C_003E8__locals0.scale = newWeight / sumOfWeights;
		average = Enumerable.ToArray<double>(Enumerable.Select<double, double>((IEnumerable<double>)(object)average, (Func<double, int, double>)((double d, int i) => d * (1.0 - CS_0024_003C_003E8__locals0.scale) + CS_0024_003C_003E8__locals0.newData[i] * CS_0024_003C_003E8__locals0.scale)));
		return average;
	}

	public void Reset()
	{
		average = Enumerable.ToArray<double>(Enumerable.Repeat<double>(0.0, average.Length));
		sumOfWeights = 0.0;
	}
}
