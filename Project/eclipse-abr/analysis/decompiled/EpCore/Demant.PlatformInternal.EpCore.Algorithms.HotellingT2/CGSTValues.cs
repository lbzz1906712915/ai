using System;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;
using System.Numerics;
using MathNet.Numerics.Distributions;
using MathNet.Numerics.IntegralTransforms;
using MathNet.Numerics.LinearAlgebra;
using MathNet.Numerics.LinearAlgebra.Complex;
using MathNet.Numerics.LinearAlgebra.Double;

namespace Demant.PlatformInternal.EpCore.Algorithms.HotellingT2;

public class CGSTValues : Object
{
	private readonly int numK;

	private const int Resolution = 1000;

	private const int MaxX = 80;

	private readonly int numberOfFutilityZeroes;

	private Vector<double> efficacyValues;

	private Vector<double> futilityValues;

	private readonly double alphaValue;

	public CGSTValues(double alphaValue, int numberOfCGSTStages)
	{
		numK = numberOfCGSTStages;
		this.alphaValue = alphaValue;
		numberOfFutilityZeroes = numberOfCGSTStages - 1;
		if (Math.Abs(alphaValue - 0.05) < 1E-08 && numK >= 1 && numK < PreComputedCGSTValues.Table5Pct.Length)
		{
			efficacyValues = new MathNet.Numerics.LinearAlgebra.Double.DenseVector(PreComputedCGSTValues.Table5Pct[numK - 1]);
		}
		else if (Math.Abs(alphaValue - 0.01) < 1E-08 && numK >= 1 && numK < PreComputedCGSTValues.Table1Pct.Length)
		{
			efficacyValues = new MathNet.Numerics.LinearAlgebra.Double.DenseVector(PreComputedCGSTValues.Table1Pct[numK - 1]);
		}
		else
		{
			GenerateCriticalDecisionBoundaries();
		}
	}

	public double EfficacyValue(int stepNumber)
	{
		//IL_001f: Unknown result type (might be due to invalid IL or missing references)
		//IL_0011: Unknown result type (might be due to invalid IL or missing references)
		//IL_0017: Unknown result type (might be due to invalid IL or missing references)
		//IL_0024: Unknown result type (might be due to invalid IL or missing references)
		if (stepNumber > 0)
		{
			Vector<double> vector = efficacyValues;
			Nullable<int> val = ((vector != null) ? new Nullable<int>(vector.Count) : default(Nullable<int>));
			if ((stepNumber <= val.GetValueOrDefault()) & val.HasValue)
			{
				return efficacyValues[stepNumber - 1];
			}
		}
		return 1.7976931348623157E+308;
	}

	public double FutilityValue(int stepNumber)
	{
		//IL_001f: Unknown result type (might be due to invalid IL or missing references)
		//IL_0011: Unknown result type (might be due to invalid IL or missing references)
		//IL_0017: Unknown result type (might be due to invalid IL or missing references)
		//IL_0024: Unknown result type (might be due to invalid IL or missing references)
		if (stepNumber > 0)
		{
			Vector<double> vector = futilityValues;
			Nullable<int> val = ((vector != null) ? new Nullable<int>(vector.Count) : default(Nullable<int>));
			if ((stepNumber <= val.GetValueOrDefault()) & val.HasValue)
			{
				return futilityValues[stepNumber - 1];
			}
		}
		return 0.0;
	}

	private double[] GenerateFutilityBounds()
	{
		double[] array = (double[])(object)new Double[numK];
		for (int i = 0; i < numberOfFutilityZeroes; i++)
		{
			array[i] = 0.0;
		}
		double num = (1.0 - alphaValue) / (double)(numK - numberOfFutilityZeroes);
		for (int j = numberOfFutilityZeroes; j < numK; j++)
		{
			array[j] = num;
		}
		return array;
	}

	private static double[] CalculateChiSq(int degreesOfFreedom)
	{
		double[] array = (double[])(object)new Double[80001];
		for (double num = 0.0; num <= 80000.0; num += 1.0)
		{
			double x = num / 1000.0 + 1E-15;
			array[(int)num] = ChiSquared.PDF(degreesOfFreedom, x);
		}
		return array;
	}

	private void GenerateCriticalDecisionBoundaries()
	{
		Vector<double> vector = new MathNet.Numerics.LinearAlgebra.Double.DenseVector(CalculateChiSq(2));
		Vector<double> v = vector / vector.Sum();
		double[] array = Enumerable.ToArray<double>(Enumerable.Repeat<double>(alphaValue / (double)numK, numK));
		double[] array2 = GenerateFutilityBounds();
		efficacyValues = new MathNet.Numerics.LinearAlgebra.Double.DenseVector(numK);
		futilityValues = new MathNet.Numerics.LinearAlgebra.Double.DenseVector(numK);
		efficacyValues[0] = -2.0 * Math.Log(array[0]);
		futilityValues[0] = -2.0 * Math.Log(1.0 - array2[0]);
		double num = Math.Round(efficacyValues[0] * 1000.0);
		double num2 = Math.Round(futilityValues[0] * 1000.0);
		_ = CultureInfo.InvariantCulture;
		for (int i = 1; i < numK; i++)
		{
			MathNet.Numerics.LinearAlgebra.Double.DenseVector denseVector = new MathNet.Numerics.LinearAlgebra.Double.DenseVector(vector.ToArray());
			for (int j = 0; j < vector.Count; j += 10)
			{
				_ = vector[j];
				_ = 0.0001;
			}
			for (double num3 = num; num3 < (double)denseVector.Count; num3 += 1.0)
			{
				denseVector[(int)num3] = 0.0;
			}
			for (int k = 0; (double)k < num2; k++)
			{
				denseVector[k] = 0.0;
			}
			Vector<double> vector2 = Convolution(v, denseVector);
			double num4 = 0.0;
			double num5 = 0.0;
			for (int l = 0; l < i; l++)
			{
				num4 += array2[l];
				num5 += array[l];
			}
			vector2 /= vector2.Sum() / (1.0 - num4 - num5);
			double area = vector2.Sum() - array[i];
			num = FindIndex((IList<double>)(object)vector2, area);
			efficacyValues[i] = num / 1000.0;
			if (array2[i] <= 1E-08)
			{
				futilityValues[i] = 0.0;
			}
			else
			{
				num2 = FindIndex((IList<double>)(object)vector2, array2[i]);
				futilityValues[i] = num2 / 1000.0;
			}
			vector = new MathNet.Numerics.LinearAlgebra.Double.DenseVector(vector2.ToArray());
		}
	}

	private static int FindIndex(IList<double> v1, double area)
	{
		int num = 0;
		double num2 = 0.0;
		int count = ((ICollection<double>)(object)v1).Count;
		while (num2 < area && num < count)
		{
			num2 += v1[num];
			num++;
		}
		return num;
	}

	private Vector<double> Convolution(Vector<double> v1, Vector<double> v2)
	{
		int num = v1.Count + v2.Count - 1;
		int num2 = NextPowerOf2(num);
		Complex[] array = (Complex[])(object)new Complex[num2];
		Complex[] array2 = (Complex[])(object)new Complex[num2];
		Array.Copy((Array)(object)v1.ToComplex().ToArray(), (Array)(object)array, v1.Count);
		Array.Copy((Array)(object)v2.ToComplex().ToArray(), (Array)(object)array2, v2.Count);
		Fourier.Forward(array, FourierOptions.AsymmetricScaling);
		Fourier.Forward(array2, FourierOptions.AsymmetricScaling);
		MathNet.Numerics.LinearAlgebra.Complex.DenseVector denseVector = new MathNet.Numerics.LinearAlgebra.Complex.DenseVector(array);
		Vector<Complex> other = new MathNet.Numerics.LinearAlgebra.Complex.DenseVector(array2);
		Complex[] array3 = denseVector.PointwiseMultiply(other).ToArray();
		Fourier.Inverse(array3, FourierOptions.AsymmetricScaling);
		Complex[] array4 = (Complex[])(object)new Complex[num];
		Array.Copy((Array)(object)array3, 0, (Array)(object)array4, 0, num);
		Vector<double> vector = new MathNet.Numerics.LinearAlgebra.Complex.DenseVector(array4).Real();
		double num3 = Math.Max(Enumerable.Max((IEnumerable<double>)(object)vector), Math.Abs(Enumerable.Min((IEnumerable<double>)(object)vector)));
		return vector / num3;
	}

	private static int NextPowerOf2(int ly)
	{
		return (int)Math.Pow(2.0, Math.Ceiling(Math.Log((double)ly) / Math.Log(2.0)));
	}
}
