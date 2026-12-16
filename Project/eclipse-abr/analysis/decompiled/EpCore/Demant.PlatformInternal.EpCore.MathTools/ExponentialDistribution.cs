using System;

namespace Demant.PlatformInternal.EpCore.MathTools;

public class ExponentialDistribution : Object
{
	private const double TwoPi = Math.PI * 2.0;

	private readonly double lambda;

	private readonly UniformDistribution random;

	public ExponentialDistribution(double lambda = 1.0, int seed = 123456789)
	{
		//IL_0022: Unknown result type (might be due to invalid IL or missing references)
		if (lambda <= 0.0)
		{
			throw new ArgumentOutOfRangeException(String.Format("ArgumentOutOfRange_MustBeLargerThanZero {0}", (object)lambda));
		}
		this.lambda = lambda;
		random = new UniformDistribution(seed);
	}

	public double NextDouble()
	{
		double num = random.NextDouble();
		return Math.Log(1.0 - num) / (0.0 - lambda);
	}

	public double NextAngle()
	{
		return Math.PI * 2.0 * (random.NextDouble() - 0.5);
	}

	public void GenerateTwoRandom(out double random1, out double random2)
	{
		double num = NextDouble();
		double num2 = NextAngle();
		random1 = num * Math.Cos(num2);
		random2 = num * Math.Sin(num2);
	}
}
