using System;
using System.Collections.Generic;
using System.Linq;
using System.Runtime.CompilerServices;

namespace Demant.PlatformInternal.EpCore.MathTools;

public class StatisticsTools : Object
{
	[CompilerGenerated]
	private sealed class _003C_003Ec__DisplayClass0_0 : Object
	{
		public double average;

		internal double _003CVariance_003Eb__0(double d)
		{
			return (d - average) * (d - average);
		}
	}

	[CompilerGenerated]
	private sealed class _003C_003Ec__DisplayClass1_0 : Object
	{
		public double avg1;

		public double avg2;

		internal double _003CCorrelation_003Eb__0(double x1, double y1)
		{
			return (x1 - avg1) * (y1 - avg2);
		}

		internal double _003CCorrelation_003Eb__1(double x)
		{
			return Math.Pow(x - avg1, 2.0);
		}

		internal double _003CCorrelation_003Eb__2(double y)
		{
			return Math.Pow(y - avg2, 2.0);
		}
	}

	public double Variance(double[] data)
	{
		_003C_003Ec__DisplayClass0_0 CS_0024_003C_003E8__locals0 = new _003C_003Ec__DisplayClass0_0();
		double num = 0.0;
		if (data.Length < 2)
		{
			return 1.0;
		}
		CS_0024_003C_003E8__locals0.average = Enumerable.Average((IEnumerable<double>)(object)data);
		num += Enumerable.Sum<double>((IEnumerable<double>)(object)data, (Func<double, double>)((double d) => (d - CS_0024_003C_003E8__locals0.average) * (d - CS_0024_003C_003E8__locals0.average)));
		return num / (double)(data.Length - 1);
	}

	public double Correlation(double[] data1, double[] data2)
	{
		//IL_000e: Unknown result type (might be due to invalid IL or missing references)
		//IL_001c: Unknown result type (might be due to invalid IL or missing references)
		//IL_0044: Unknown result type (might be due to invalid IL or missing references)
		_003C_003Ec__DisplayClass1_0 CS_0024_003C_003E8__locals0 = new _003C_003Ec__DisplayClass1_0();
		if (data1 == null)
		{
			throw new ArgumentNullException("ArgumentNullException_CannotBeNull data1");
		}
		if (data2 == null)
		{
			throw new ArgumentNullException("ArgumentNullException_CannotBeNull data2");
		}
		if (data1.Length != data2.Length)
		{
			throw new ArgumentException(String.Format("ArgumentException_MustHaveSameLength l1={0}, l2={1}", (object)data1.Length, (object)data2.Length));
		}
		CS_0024_003C_003E8__locals0.avg1 = Enumerable.Average((IEnumerable<double>)(object)data1);
		CS_0024_003C_003E8__locals0.avg2 = Enumerable.Average((IEnumerable<double>)(object)data2);
		double num = Enumerable.Sum(Enumerable.Zip<double, double, double>((IEnumerable<double>)(object)data1, (IEnumerable<double>)(object)data2, (Func<double, double, double>)((double x1, double y1) => (x1 - CS_0024_003C_003E8__locals0.avg1) * (y1 - CS_0024_003C_003E8__locals0.avg2))));
		double num2 = Enumerable.Sum<double>((IEnumerable<double>)(object)data1, (Func<double, double>)((double x) => Math.Pow(x - CS_0024_003C_003E8__locals0.avg1, 2.0)));
		double num3 = Enumerable.Sum<double>((IEnumerable<double>)(object)data2, (Func<double, double>)((double y) => Math.Pow(y - CS_0024_003C_003E8__locals0.avg2, 2.0)));
		return num / Math.Sqrt(num2 * num3);
	}
}
