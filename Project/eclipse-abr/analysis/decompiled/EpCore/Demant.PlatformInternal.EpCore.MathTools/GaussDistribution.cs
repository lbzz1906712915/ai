using System;

namespace Demant.PlatformInternal.EpCore.MathTools;

public class GaussDistribution : Object
{
	private UniformDistribution rnd = new UniformDistribution(1234567890);

	private bool secondaryRandomAvailable;

	private double randomPhase;

	public double CreateMemberInNormalDistribution(double mean, double stdDev)
	{
		return mean + GaussRandom() * stdDev;
	}

	public double CreateMemberInUniformDistribution(double mean, double width)
	{
		return (rnd.NextDouble() - 0.5) * width + mean;
	}

	public void Seed(int seed)
	{
		rnd = new UniformDistribution(seed);
	}

	private double GaussRandom()
	{
		if (secondaryRandomAvailable)
		{
			secondaryRandomAvailable = false;
			return randomPhase;
		}
		double num = 2.0 * rnd.NextDouble() - 1.0;
		double num2 = 2.0 * rnd.NextDouble() - 1.0;
		double num3 = num * num + num2 * num2;
		if (num3 <= 0.0 || num3 > 1.0)
		{
			return GaussRandom();
		}
		double num4 = Math.Sqrt(-2.0 * Math.Log(num3) / num3);
		randomPhase = num2 * num4;
		secondaryRandomAvailable = true;
		return num * num4;
	}
}
