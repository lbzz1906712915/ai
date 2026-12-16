using System;
using System.Collections.Generic;
using System.Linq;
using System.Runtime.CompilerServices;
using System.Threading;
using System.Threading.Tasks;
using Demant.PlatformInternal.EpCore.MathTools;
using MathNet.Numerics;
using MathNet.Numerics.IntegralTransforms;
using MathNet.Numerics.LinearAlgebra;
using MathNet.Numerics.LinearAlgebra.Double;
using MathNet.Numerics.Statistics;

namespace Demant.PlatformInternal.EpCore.Algorithms.HotellingT2;

internal class HotellingT2BootstrappingFrequencyDomain : Object
{
	[CompilerGenerated]
	private sealed class _003C_003Ec__DisplayClass14_0 : Object
	{
		public List<double[]> lists;

		public HotellingT2BootstrappingFrequencyDomain _003C_003E4__this;

		public Vector<double> psdEst;

		public int threadCount;

		public Vector<double> rs;

		public Random rnd;
	}

	[CompilerGenerated]
	private sealed class _003C_003Ec__DisplayClass14_1 : Object
	{
		public int c;

		public _003C_003Ec__DisplayClass14_0 CS_0024_003C_003E8__locals1;

		internal void _003CCalculateDistribution_003Eb__0()
		{
			CS_0024_003C_003E8__locals1.lists[c] = CS_0024_003C_003E8__locals1._003C_003E4__this.GenerateSurrogatesHT2(CS_0024_003C_003E8__locals1.psdEst, CS_0024_003C_003E8__locals1._003C_003E4__this.hotellingT2Settings.NumberOfBootstrapping / CS_0024_003C_003E8__locals1.threadCount, CS_0024_003C_003E8__locals1.rs.Count, CS_0024_003C_003E8__locals1.rnd.Next(1, 100000));
		}
	}

	private readonly HotellingT2Settings hotellingT2Settings;

	private readonly double sampleRate;

	private readonly ManualResetEventSlim manualResetEvent = new ManualResetEventSlim();

	private bool endBootstrapping = true;

	private int epochLen = 1;

	private Vector<double> filteredData;

	private int originalSampleLength;

	[field: CompilerGenerated]
	public bool IsRunning
	{
		[CompilerGenerated]
		get;
		[CompilerGenerated]
		private set;
	}

	public HotellingT2BootstrappingFrequencyDomain(HotellingT2Settings settings)
	{
		//IL_0001: Unknown result type (might be due to invalid IL or missing references)
		//IL_000b: Expected O, but got Unknown
		hotellingT2Settings = settings;
		sampleRate = 5000.0;
	}

	public void StopCalculation()
	{
		endBootstrapping = true;
		manualResetEvent.Wait();
	}

	public double CalculatePValue(List<double[]> abrEpochs, double ht2)
	{
		double[] bootstrappedValues = CalculateDistribution(abrEpochs);
		return PValueCalculator.CalculatePValue(ht2, bootstrappedValues);
	}

	public double[] CalculateDistribution(List<double[]> abrEpochs)
	{
		//IL_00bf: Unknown result type (might be due to invalid IL or missing references)
		//IL_00c9: Expected O, but got Unknown
		//IL_010a: Unknown result type (might be due to invalid IL or missing references)
		//IL_0114: Expected O, but got Unknown
		//IL_010f: Unknown result type (might be due to invalid IL or missing references)
		//IL_0116: Expected O, but got Unknown
		//IL_014b: Unknown result type (might be due to invalid IL or missing references)
		//IL_0150: Unknown result type (might be due to invalid IL or missing references)
		_003C_003Ec__DisplayClass14_0 _003C_003Ec__DisplayClass14_ = new _003C_003Ec__DisplayClass14_0();
		_003C_003Ec__DisplayClass14_._003C_003E4__this = this;
		if (!endBootstrapping)
		{
			StopCalculation();
		}
		IsRunning = true;
		endBootstrapping = false;
		epochLen = Enumerable.First<double[]>((IEnumerable<double[]>)(object)abrEpochs).Length;
		originalSampleLength = epochLen * abrEpochs.Count;
		Vector<double> vector = default(Vector<double>);
		Vector<double> vector2 = default(Vector<double>);
		TupleExtensions.Deconstruct<Vector<double>, Vector<double>>(GenerateTimeSeries((IReadOnlyCollection<double[]>)(object)abrEpochs), ref vector, ref vector2);
		Vector<double> rCaSub = vector;
		Vector<double> vector3 = vector2;
		filteredData = EstimateRmsEnvelope(rCaSub);
		_003C_003Ec__DisplayClass14_.rs = vector3.PointwiseDivide(filteredData);
		_003C_003Ec__DisplayClass14_.psdEst = AlternativeEstimatePsd(_003C_003Ec__DisplayClass14_.rs);
		_003C_003Ec__DisplayClass14_.threadCount = hotellingT2Settings.NumberOfThreadsForBootstrapping;
		Task[] array = (Task[])(object)new Task[_003C_003Ec__DisplayClass14_.threadCount];
		_003C_003Ec__DisplayClass14_.lists = new List<double[]>();
		_003C_003Ec__DisplayClass14_.rnd = new Random(1234567890);
		for (int i = 0; i < _003C_003Ec__DisplayClass14_.threadCount; i++)
		{
			_003C_003Ec__DisplayClass14_1 CS_0024_003C_003E8__locals0 = new _003C_003Ec__DisplayClass14_1();
			CS_0024_003C_003E8__locals0.CS_0024_003C_003E8__locals1 = _003C_003Ec__DisplayClass14_;
			CS_0024_003C_003E8__locals0.CS_0024_003C_003E8__locals1.lists.Add((double[])(object)new Double[epochLen]);
			CS_0024_003C_003E8__locals0.c = i;
			Task val = new Task((Action)delegate
			{
				CS_0024_003C_003E8__locals0.CS_0024_003C_003E8__locals1.lists[CS_0024_003C_003E8__locals0.c] = CS_0024_003C_003E8__locals0.CS_0024_003C_003E8__locals1._003C_003E4__this.GenerateSurrogatesHT2(CS_0024_003C_003E8__locals0.CS_0024_003C_003E8__locals1.psdEst, CS_0024_003C_003E8__locals0.CS_0024_003C_003E8__locals1._003C_003E4__this.hotellingT2Settings.NumberOfBootstrapping / CS_0024_003C_003E8__locals0.CS_0024_003C_003E8__locals1.threadCount, CS_0024_003C_003E8__locals0.CS_0024_003C_003E8__locals1.rs.Count, CS_0024_003C_003E8__locals0.CS_0024_003C_003E8__locals1.rnd.Next(1, 100000));
			});
			array[CS_0024_003C_003E8__locals0.c] = val;
			val.Start();
		}
		Task.WaitAll(array);
		List<double> val2 = new List<double>();
		Enumerator<double[]> enumerator = _003C_003Ec__DisplayClass14_.lists.GetEnumerator();
		try
		{
			while (enumerator.MoveNext())
			{
				double[] current = enumerator.Current;
				val2.AddRange((IEnumerable<double>)(object)current);
			}
		}
		finally
		{
			((IDisposable)enumerator).Dispose();
		}
		manualResetEvent.Set();
		IsRunning = false;
		return val2.ToArray();
	}

	private Tuple<Vector<double>, Vector<double>> GenerateTimeSeries(IReadOnlyCollection<double[]> epochs)
	{
		int count = epochs.Count;
		Matrix<double> matrix = new DenseMatrix(0, epochLen);
		matrix = Enumerable.Aggregate<double[], Matrix<double>>((IEnumerable<double[]>)(object)epochs, matrix, (Func<Matrix<double>, double[], Matrix<double>>)((Matrix<double> current, double[] epoch) => current.InsertRow(current.RowCount, new DenseVector(epoch))));
		Vector<double> vector = matrix.ColumnSums() / count;
		Vector<double> vector2 = new DenseVector(count * epochLen);
		Vector<double> destination = new DenseVector(count * epochLen);
		for (int i = 0; i < count; i++)
		{
			matrix.Row(i).CopySubVectorTo(vector2, 0, i * epochLen, epochLen);
			(matrix.Row(i) - vector).CopySubVectorTo(destination, 0, i * epochLen, epochLen);
		}
		double[] storage = ReSample((IReadOnlyList<double>)(object)vector2.ToArray(), NextPowerOf2(vector2.Count));
		vector2 = new DenseVector(storage);
		destination = new DenseVector(storage);
		double num = Enumerable.Average((IEnumerable<double>)(object)vector2);
		double num2 = Statistics.StandardDeviation((IEnumerable<double>)(object)vector2);
		double num3 = Enumerable.Average((IEnumerable<double>)(object)destination);
		double num4 = Statistics.StandardDeviation((IEnumerable<double>)(object)destination);
		destination = destination - num3 + num;
		destination = destination / num4 * num2;
		return new Tuple<Vector<double>, Vector<double>>(destination, vector2);
	}

	private Vector<double> EstimateRmsEnvelope(Vector<double> rCaSub)
	{
		int count = rCaSub.Count;
		int num = (int)sampleRate / 5;
		Vector<double> vector = new DenseVector(Enumerable.ToArray<double>(Enumerable.Repeat<double>(1.0, num))) * Math.Sqrt(Enumerable.Average((IEnumerable<double>)(object)rCaSub.SubVector(0, num).PointwisePower(2.0)));
		DenseVector denseVector = new DenseVector(Enumerable.ToArray<double>(Enumerable.Repeat<double>(1.0, num))) * Math.Sqrt(Enumerable.Average((IEnumerable<double>)(object)rCaSub.SubVector(count - num, num).PointwisePower(2.0)));
		Vector<double> vector2 = new DenseVector(count + 2 * num);
		vector.CopySubVectorTo(vector2, 0, 0, num);
		rCaSub.CopySubVectorTo(vector2, 0, num, count);
		denseVector.CopySubVectorTo(vector2, 0, num + count, num);
		double[] array = Enumerable.ToArray<double>(Statistics.MovingAverage((IEnumerable<double>)(object)new DenseVector(Enumerable.ToArray<double>(Statistics.MovingAverage((IEnumerable<double>)(object)vector2.PointwisePower(2.0), 2 * num))).PointwiseSqrt(), 2 * num));
		double[] array2 = (double[])(object)new Double[count];
		Array.Copy((Array)(object)array, 2 * num, (Array)(object)array2, 0, count);
		return new DenseVector(array2);
	}

	private Vector<double> AlternativeEstimatePsd(Vector<double> rs)
	{
		int num = NextPowerOf2(rs.Count);
		int num2 = num / 2;
		double num3 = sampleRate / (double)num;
		int num4 = num / 1024;
		DenseVector other = new DenseVector(Window.HannPeriodic(1024));
		double num5 = Math.Max(1.0, Math.Floor((double)(rs.Count - 1024) / 512.0));
		Matrix<double> matrix = new DenseMatrix((int)num5, 1024);
		for (int i = 0; (double)i < num5; i++)
		{
			double num6 = (double)i * 512.0;
			double[] array = rs.SubVector((int)num6, 1024).PointwiseMultiply(other).ToArray();
			double[] array2 = Enumerable.ToArray<double>(Enumerable.Repeat<double>(0.0, 1024));
			Fourier.Forward(array, array2, FourierOptions.AsymmetricScaling);
			double[] array3 = (double[])(object)new Double[1024];
			for (int j = 0; j < 1024; j++)
			{
				array3[j] = Math.Sqrt(array[j] * array[j] + array2[j] * array2[j]);
			}
			matrix.SetRow(i, array3);
		}
		double num7 = Enumerable.Average((IEnumerable<double>)(object)rs.PointwisePower(2.0));
		Vector<double> vector = ((matrix / num).PointwisePower(2.0) / num3).ColumnSums() / matrix.RowCount;
		vector *= num7 / vector.Sum() / num3 / (double)num4;
		vector = new DenseVector(Enumerable.ToArray<double>(Statistics.MovingAverage((IEnumerable<double>)(object)vector, 10)));
		Vector<double> vector2 = new DenseVector(num);
		bool flag = true;
		double num8 = 0.0;
		double num9 = 0.0;
		for (int k = 0; k < num2; k++)
		{
			int num10 = k % num4;
			double num12;
			if (num10 != 0)
			{
				if (flag)
				{
					int num11 = k / num4;
					num8 = vector[num11];
					num9 = vector[num11 + 1];
					flag = false;
				}
				num12 = ((double)(num4 - num10) * num8 + (double)num10 * num9) / (double)num4;
			}
			else
			{
				num12 = vector[k / num4];
				flag = true;
			}
			int index = k;
			double value = (vector2[num - k - 1] = num12);
			vector2[index] = value;
		}
		return vector2;
	}

	private double[] GenerateSurrogate(IList<double> psdEst, int timeLength, ExponentialDistribution randomGenerator)
	{
		int count = ((ICollection<double>)(object)psdEst).Count;
		int num = count / 2;
		double[] array = (double[])(object)new Double[count];
		double[] array2 = (double[])(object)new Double[count];
		double num2 = sampleRate / (double)count;
		for (int i = 0; i <= num; i++)
		{
			double num3 = randomGenerator.NextAngle();
			double num4 = Math.Sqrt(randomGenerator.NextDouble() * psdEst[i] * num2) * (double)count;
			if (i == 0)
			{
				array[i] = num4;
				array2[i] = 0.0;
			}
			else
			{
				array[i] = (array[count - i] = num4 * Math.Cos(num3));
				array2[i] = num4 * Math.Sin(num3);
				array2[count - i] = 0.0 - array2[i];
			}
		}
		Fourier.Inverse(array, array2);
		double[] array3 = (double[])(object)new Double[timeLength];
		Array.Copy((Array)(object)array, (Array)(object)array3, timeLength);
		for (int j = 0; j < timeLength; j++)
		{
			array3[j] *= filteredData[j];
		}
		return array3;
	}

	public double[] GenerateSurrogatesHT2(Vector<double> psdEst, int bootReps, int timeLength, int randomNumber)
	{
		//IL_000f: Unknown result type (might be due to invalid IL or missing references)
		//IL_0014: Unknown result type (might be due to invalid IL or missing references)
		List<double> val = new List<double>();
		DateTime now = DateTime.Now;
		ExponentialDistribution randomGenerator = new ExponentialDistribution(1.0, (int)((DateTime)(ref now)).Ticks * randomNumber);
		for (int i = 0; i < bootReps; i++)
		{
			if (endBootstrapping)
			{
				break;
			}
			double[] surrogate = ReSample((IReadOnlyList<double>)(object)GenerateSurrogate((IList<double>)(object)psdEst, timeLength, randomGenerator), originalSampleLength);
			val.Add(CalculateHT2(surrogate));
		}
		return val.ToArray();
	}

	private double CalculateHT2(double[] surrogate)
	{
		HotellingT2Statistics hotellingT2Statistics = new HotellingT2Statistics(hotellingT2Settings);
		List<double[]> val = new List<double[]>();
		int numberOfEpochForEachStatisticalTest = hotellingT2Settings.NumberOfEpochForEachStatisticalTest;
		for (int i = 0; i < numberOfEpochForEachStatisticalTest; i++)
		{
			double[] array = (double[])(object)new Double[epochLen];
			Array.Copy((Array)(object)surrogate, i * epochLen, (Array)(object)array, 0, epochLen);
			val.Add(array);
		}
		return hotellingT2Statistics.CalculateHT2(val);
	}

	private static int NextPowerOf2(int ly)
	{
		return (int)Math.Pow(2.0, Math.Ceiling(Math.Log((double)ly) / Math.Log(2.0)));
	}

	private static double[] ReSample(IReadOnlyList<double> source, int n)
	{
		int count = ((IReadOnlyCollection<double>)(object)source).Count;
		double[] array = (double[])(object)new Double[n];
		array[0] = source[0];
		array[n - 1] = source[count - 1];
		double num = ((double)count - 1.0) / (double)(n - 1);
		for (int i = 1; i < n - 1; i++)
		{
			double num2 = (double)i * num;
			int num3 = (int)num2;
			double num4 = source[num3];
			double num5 = source[num3 + 1];
			array[i] = num4 + (num5 - num4) * (num2 - (double)num3);
		}
		return array;
	}
}
