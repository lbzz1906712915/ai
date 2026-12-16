using System;

namespace Demant.PlatformInternal.EpCore.MathTools;

public class UniformDistribution : Object
{
	private const int Mseed = 161803398;

	private int inext;

	private int inextp;

	private readonly int[] seedArray = (int[])(object)new Int32[56];

	public UniformDistribution()
		: this(Environment.TickCount)
	{
	}

	public UniformDistribution(int seed)
	{
		int num = ((seed == -2147483648) ? 2147483647 : Math.Abs(seed));
		int num2 = 161803398 - num;
		seedArray[55] = num2;
		int num3 = 1;
		for (int i = 1; i < 55; i++)
		{
			int num4 = 21 * i % 55;
			seedArray[num4] = num3;
			num3 = num2 - num3;
			if (num3 < 0)
			{
				num3 += 2147483647;
			}
			num2 = seedArray[num4];
		}
		for (int j = 1; j < 5; j++)
		{
			for (int k = 1; k < 56; k++)
			{
				seedArray[k] -= seedArray[1 + (k + 30) % 55];
				if (seedArray[k] < 0)
				{
					seedArray[k] += 2147483647;
				}
			}
		}
		inext = 0;
		inextp = 21;
	}

	protected virtual double Sample()
	{
		return (double)InternalSample() * 4.656612875245797E-10;
	}

	private int InternalSample()
	{
		int num = inext;
		int num2 = inextp;
		if (++num >= 56)
		{
			num = 1;
		}
		if (++num2 >= 56)
		{
			num2 = 1;
		}
		int num3 = seedArray[num] - seedArray[num2];
		if (num3 == 2147483647)
		{
			num3--;
		}
		if (num3 < 0)
		{
			num3 += 2147483647;
		}
		seedArray[num] = num3;
		inext = num;
		inextp = num2;
		return num3;
	}

	public virtual int Next()
	{
		return InternalSample();
	}

	private double GetSampleForLargeRange()
	{
		int num = InternalSample();
		if (InternalSample() % 2 == 0)
		{
			num = -num;
		}
		return ((double)num + 2147483646.0) / 4294967293.0;
	}

	public virtual int Next(int minValue, int maxValue)
	{
		//IL_001f: Unknown result type (might be due to invalid IL or missing references)
		if (minValue > maxValue)
		{
			throw new ArgumentOutOfRangeException("minValue", String.Format("Argument_MinMaxValue {0} {1}", (object)minValue, (object)maxValue));
		}
		long num = (long)maxValue - (long)minValue;
		if (num <= 2147483647)
		{
			return (int)(Sample() * (double)num) + minValue;
		}
		return (int)((long)(GetSampleForLargeRange() * (double)num) + minValue);
	}

	public virtual int Next(int maxValue)
	{
		//IL_0019: Unknown result type (might be due to invalid IL or missing references)
		if (maxValue < 0)
		{
			throw new ArgumentOutOfRangeException("maxValue", String.Format("ArgumentOutOfRange_MustBePositive {0}", (object)maxValue));
		}
		return (int)(Sample() * (double)maxValue);
	}

	public virtual double NextDouble()
	{
		return Sample();
	}

	public virtual void NextBytes(byte[] buffer)
	{
		//IL_0008: Unknown result type (might be due to invalid IL or missing references)
		if (buffer == null)
		{
			throw new ArgumentNullException("buffer");
		}
		for (int i = 0; i < buffer.Length; i++)
		{
			buffer[i] = (byte)(InternalSample() % 256);
		}
	}
}
