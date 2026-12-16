using System;
using MathNet.Numerics;
using MathNet.Numerics.Distributions;

namespace Demant.PlatformInternal.EpCore.Algorithms.Fmpi;

internal static class PValueCorrection : Object
{
	public static double GetCorrection(double fValue, double dofX1, double dofX2, double passRate, double actualAlpha)
	{
		try
		{
			double num = FisherSnedecor.CDF(dofX1, dofX2, fValue);
			double num2 = ((!(num <= 1.0 - actualAlpha)) ? ((num - (1.0 - actualAlpha)) * (1.0 - passRate) / actualAlpha + passRate) : (num * passRate / (1.0 - actualAlpha)));
			return Math.Max(num2, 1E-06);
		}
		catch (NonConvergenceException)
		{
			return 1E-06;
		}
	}
}
