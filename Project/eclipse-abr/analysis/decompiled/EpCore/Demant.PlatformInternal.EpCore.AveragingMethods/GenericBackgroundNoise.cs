using System;
using System.Collections.Generic;
using System.Linq;
using System.Runtime.CompilerServices;

namespace Demant.PlatformInternal.EpCore.AveragingMethods;

internal class GenericBackgroundNoise : Object
{
	[CompilerGenerated]
	private sealed class _003C_003Ec__DisplayClass5_0 : Object
	{
		public double[] newData;

		public GenericBackgroundNoise _003C_003E4__this;

		internal double _003CCalculateBackgroundNoise_003Eb__0(double d, int i)
		{
			return d + newData[i];
		}

		internal double _003CCalculateBackgroundNoise_003Eb__1(double d, int i)
		{
			return d + Math.Pow(newData[i], 2.0);
		}

		internal double _003CCalculateBackgroundNoise_003Eb__2(double d, int i)
		{
			return (d / _003C_003E4__this.numberOfEpochs - Math.Pow(_003C_003E4__this.sumOfX[i] / _003C_003E4__this.numberOfEpochs, 2.0)) * _003C_003E4__this.numberOfEpochs / (_003C_003E4__this.numberOfEpochs - 1.0);
		}
	}

	private double numberOfEpochs;

	private double[] sumOfX;

	private double[] sumOfXSquared;

	private readonly object lockObject = (object)new Object();

	public GenericBackgroundNoise(int dataSize)
	{
		//IL_0001: Unknown result type (might be due to invalid IL or missing references)
		//IL_000b: Expected O, but got Unknown
		numberOfEpochs = 0.0;
	}

	public double CalculateBackgroundNoise(double[] newData)
	{
		_003C_003Ec__DisplayClass5_0 CS_0024_003C_003E8__locals0 = new _003C_003Ec__DisplayClass5_0();
		CS_0024_003C_003E8__locals0.newData = newData;
		CS_0024_003C_003E8__locals0._003C_003E4__this = this;
		lock (lockObject)
		{
			if (sumOfX == null)
			{
				sumOfX = Enumerable.ToArray<double>(Enumerable.Repeat<double>(0.0, CS_0024_003C_003E8__locals0.newData.Length));
			}
			if (sumOfXSquared == null)
			{
				sumOfXSquared = Enumerable.ToArray<double>(Enumerable.Repeat<double>(0.0, CS_0024_003C_003E8__locals0.newData.Length));
			}
			numberOfEpochs += 1.0;
			sumOfX = Enumerable.ToArray<double>(Enumerable.Select<double, double>((IEnumerable<double>)(object)sumOfX, (Func<double, int, double>)((double d, int i) => d + CS_0024_003C_003E8__locals0.newData[i])));
			sumOfXSquared = Enumerable.ToArray<double>(Enumerable.Select<double, double>((IEnumerable<double>)(object)sumOfXSquared, (Func<double, int, double>)((double d, int i) => d + Math.Pow(CS_0024_003C_003E8__locals0.newData[i], 2.0))));
			if (numberOfEpochs < 2.0)
			{
				return 1.7976931348623157E+308;
			}
			return Math.Sqrt(Enumerable.Average((IEnumerable<double>)(object)Enumerable.ToArray<double>(Enumerable.Select<double, double>((IEnumerable<double>)(object)sumOfXSquared, (Func<double, int, double>)((double d, int i) => (d / CS_0024_003C_003E8__locals0._003C_003E4__this.numberOfEpochs - Math.Pow(CS_0024_003C_003E8__locals0._003C_003E4__this.sumOfX[i] / CS_0024_003C_003E8__locals0._003C_003E4__this.numberOfEpochs, 2.0)) * CS_0024_003C_003E8__locals0._003C_003E4__this.numberOfEpochs / (CS_0024_003C_003E8__locals0._003C_003E4__this.numberOfEpochs - 1.0))))) / numberOfEpochs);
		}
	}

	public void Reset()
	{
		lock (lockObject)
		{
			numberOfEpochs = 0.0;
			sumOfX = null;
			sumOfXSquared = null;
		}
	}
}
