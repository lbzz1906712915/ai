using System;
using System.Collections.Generic;
using System.Linq;
using System.Runtime.CompilerServices;
using MathNet.Numerics.IntegralTransforms;

namespace Demant.PlatformInternal.EpCore.Algorithms.Fmpi;

internal class DofCalculator : Object
{
	[CompilerGenerated]
	private sealed class _003C_003Ec__DisplayClass0_0 : Object
	{
		public double[] im;

		public double[] re;

		internal double _003CCalculateNumeratorPsd_003Eb__0(double i, int j)
		{
			return (Math.Pow(i, 2.0) + Math.Pow(im[j], 2.0)) * (double)re.Length;
		}
	}

	public double[] CalculateNumeratorPsd(double[] averagedLongEpoch)
	{
		_003C_003Ec__DisplayClass0_0 CS_0024_003C_003E8__locals0 = new _003C_003Ec__DisplayClass0_0();
		CS_0024_003C_003E8__locals0.re = Enumerable.ToArray<double>((IEnumerable<double>)(object)averagedLongEpoch);
		CS_0024_003C_003E8__locals0.im = (double[])(object)new Double[CS_0024_003C_003E8__locals0.re.Length];
		Fourier.Forward(CS_0024_003C_003E8__locals0.re, CS_0024_003C_003E8__locals0.im);
		return Enumerable.ToArray<double>(Enumerable.Take<double>(Enumerable.Select<double, double>((IEnumerable<double>)(object)CS_0024_003C_003E8__locals0.re, (Func<double, int, double>)((double i, int j) => (Math.Pow(i, 2.0) + Math.Pow(CS_0024_003C_003E8__locals0.im[j], 2.0)) * (double)CS_0024_003C_003E8__locals0.re.Length)), averagedLongEpoch.Length / 2 + 1));
	}

	public double DofFromPsdOrWeights(double[] psd)
	{
		double num = Math.Pow(Enumerable.Sum((IEnumerable<double>)(object)psd), 2.0);
		double num2 = Enumerable.Sum(Enumerable.Select<double, double>((IEnumerable<double>)(object)psd, (Func<double, double>)((double d) => d * d)));
		return 2.0 * num / num2;
	}
}
