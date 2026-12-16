using System;
using System.Collections.Generic;
using System.Linq;
using System.Runtime.CompilerServices;
using Demant.Interface.Hardware.Ep.Data;
using Demant.PlatformInternal.EpCore.Analyzers;
using Demant.PlatformInternal.EpCore.Data;
using Demant.PlatformInternal.Interface.HardwareControl.Abr;
using MathNet.Numerics.IntegralTransforms;

namespace Demant.PlatformInternal.EpCore.AveragingMethods;

public class ComplexFftAverage : Object, IAverageMethod, IAnalyzer
{
	[CompilerGenerated]
	private sealed class _003C_003Ec__DisplayClass10_0 : Object
	{
		public ComplexFftAverage _003C_003E4__this;

		public int c;

		public Func<double, int, double> _003C_003E9__8;

		public Func<double, int, double> _003C_003E9__10;

		public Func<double, int, double> _003C_003E9__12;

		internal double _003CProcess_003Eb__8(double r, int i)
		{
			return Math.Sqrt(r * r + _003C_003E4__this.imaginaryAll[c][i] * _003C_003E4__this.imaginaryAll[c][i]) / (double)(2 * _003C_003E4__this.epochCount);
		}

		internal double _003CProcess_003Eb__10(double r, int i)
		{
			return Math.Sqrt(r * r + _003C_003E4__this.imaginaryA[c][i] * _003C_003E4__this.imaginaryA[c][i]) / (double)_003C_003E4__this.epochCount;
		}

		internal double _003CProcess_003Eb__12(double r, int i)
		{
			return Math.Sqrt(r * r + _003C_003E4__this.imaginaryB[c][i] * _003C_003E4__this.imaginaryB[c][i]) / (double)_003C_003E4__this.epochCount;
		}
	}

	[CompilerGenerated]
	private sealed class _003C_003Ec__DisplayClass10_1 : Object
	{
		public double[] real;

		public double[] imag;

		internal double _003CProcess_003Eb__0(double r, int j)
		{
			return r + real[j];
		}

		internal double _003CProcess_003Eb__1(double r, int j)
		{
			return r + imag[j];
		}

		internal double _003CProcess_003Eb__2(double r, int j)
		{
			return r + real[j];
		}

		internal double _003CProcess_003Eb__3(double r, int j)
		{
			return r + imag[j];
		}
	}

	[CompilerGenerated]
	private sealed class _003C_003Ec__DisplayClass10_2 : Object
	{
		public double[] real;

		public double[] imag;

		internal double _003CProcess_003Eb__4(double r, int j)
		{
			return r + real[j];
		}

		internal double _003CProcess_003Eb__5(double r, int j)
		{
			return r + imag[j];
		}

		internal double _003CProcess_003Eb__6(double r, int j)
		{
			return r + real[j];
		}

		internal double _003CProcess_003Eb__7(double r, int j)
		{
			return r + imag[j];
		}
	}

	[CompilerGenerated]
	private sealed class _003C_003Ec__DisplayClass12_0 : Object
	{
		public int epochLength;

		internal double[] _003CInitialize_003Eb__0(double[] _)
		{
			return (double[])(object)new Double[epochLength];
		}

		internal double[] _003CInitialize_003Eb__1(double[] _)
		{
			return (double[])(object)new Double[epochLength];
		}

		internal double[] _003CInitialize_003Eb__2(double[] _)
		{
			return (double[])(object)new Double[epochLength];
		}

		internal double[] _003CInitialize_003Eb__3(double[] _)
		{
			return (double[])(object)new Double[epochLength];
		}

		internal double[] _003CInitialize_003Eb__4(double[] _)
		{
			return (double[])(object)new Double[epochLength];
		}

		internal double[] _003CInitialize_003Eb__5(double[] _)
		{
			return (double[])(object)new Double[epochLength];
		}
	}

	private int dataSize;

	private double[][] realAll;

	private double[][] realA;

	private double[][] realB;

	private double[][] imaginaryAll;

	private double[][] imaginaryA;

	private double[][] imaginaryB;

	private int epochCount;

	private List<GenericBackgroundNoise> backgroundNoises;

	public ComplexFftAverage(int dataSize)
	{
		epochCount = 0;
	}

	public AnalyzerData Process(AnalyzerData analyzerData)
	{
		_003C_003Ec__DisplayClass10_0 CS_0024_003C_003E8__locals0 = new _003C_003Ec__DisplayClass10_0();
		CS_0024_003C_003E8__locals0._003C_003E4__this = this;
		epochCount++;
		dataSize = Enumerable.First<EegData>((IEnumerable<EegData>)(object)analyzerData.ABuffer.EegDatas).DataRecordingFilter.Length;
		int num = analyzerData.ABuffer.EegDatas.Length;
		if (realAll == null || realAll.Length != num)
		{
			Initialize(num, dataSize);
		}
		_ = new Double[4];
		double[] array = (double[])(object)new Double[num];
		for (int k = 0; k < num; k++)
		{
			_003C_003Ec__DisplayClass10_1 CS_0024_003C_003E8__locals1 = new _003C_003Ec__DisplayClass10_1();
			CS_0024_003C_003E8__locals1.real = Enumerable.ToArray<double>((IEnumerable<double>)(object)analyzerData.ABuffer.EegDatas[k].DataRecordingFilter);
			CS_0024_003C_003E8__locals1.imag = (double[])(object)new Double[CS_0024_003C_003E8__locals1.real.Length];
			Fourier.Forward(CS_0024_003C_003E8__locals1.real, CS_0024_003C_003E8__locals1.imag);
			realAll[k] = Enumerable.ToArray<double>(Enumerable.Select<double, double>((IEnumerable<double>)(object)realAll[k], (Func<double, int, double>)((double r, int j) => r + CS_0024_003C_003E8__locals1.real[j])));
			imaginaryAll[k] = Enumerable.ToArray<double>(Enumerable.Select<double, double>((IEnumerable<double>)(object)imaginaryAll[k], (Func<double, int, double>)((double r, int j) => r + CS_0024_003C_003E8__locals1.imag[j])));
			realA[k] = Enumerable.ToArray<double>(Enumerable.Select<double, double>((IEnumerable<double>)(object)realA[k], (Func<double, int, double>)((double r, int j) => r + CS_0024_003C_003E8__locals1.real[j])));
			imaginaryA[k] = Enumerable.ToArray<double>(Enumerable.Select<double, double>((IEnumerable<double>)(object)imaginaryA[k], (Func<double, int, double>)((double r, int j) => r + CS_0024_003C_003E8__locals1.imag[j])));
			array[k] = backgroundNoises[k].CalculateBackgroundNoise(analyzerData.ABuffer.EegDatas[k].DataRecordingFilter);
		}
		for (int l = 0; l < num; l++)
		{
			_003C_003Ec__DisplayClass10_2 CS_0024_003C_003E8__locals2 = new _003C_003Ec__DisplayClass10_2();
			CS_0024_003C_003E8__locals2.real = Enumerable.ToArray<double>((IEnumerable<double>)(object)analyzerData.BBuffer.EegDatas[l].DataRecordingFilter);
			CS_0024_003C_003E8__locals2.imag = (double[])(object)new Double[CS_0024_003C_003E8__locals2.real.Length];
			Fourier.Forward(CS_0024_003C_003E8__locals2.real, CS_0024_003C_003E8__locals2.imag);
			realAll[l] = Enumerable.ToArray<double>(Enumerable.Select<double, double>((IEnumerable<double>)(object)realAll[l], (Func<double, int, double>)((double r, int j) => r + CS_0024_003C_003E8__locals2.real[j])));
			imaginaryAll[l] = Enumerable.ToArray<double>(Enumerable.Select<double, double>((IEnumerable<double>)(object)imaginaryAll[l], (Func<double, int, double>)((double r, int j) => r + CS_0024_003C_003E8__locals2.imag[j])));
			realB[l] = Enumerable.ToArray<double>(Enumerable.Select<double, double>((IEnumerable<double>)(object)realB[l], (Func<double, int, double>)((double r, int j) => r + CS_0024_003C_003E8__locals2.real[j])));
			imaginaryB[l] = Enumerable.ToArray<double>(Enumerable.Select<double, double>((IEnumerable<double>)(object)imaginaryB[l], (Func<double, int, double>)((double r, int j) => r + CS_0024_003C_003E8__locals2.imag[j])));
			array[l] = backgroundNoises[l].CalculateBackgroundNoise(analyzerData.BBuffer.EegDatas[l].DataRecordingFilter);
		}
		AverageData[] array2 = new AverageData[num];
		CS_0024_003C_003E8__locals0.c = 0;
		while (CS_0024_003C_003E8__locals0.c < num)
		{
			double[] totalAverage = Enumerable.ToArray<double>(Enumerable.Select<double, double>(Enumerable.Take<double>(Enumerable.Select<double, double>((IEnumerable<double>)(object)realAll[CS_0024_003C_003E8__locals0.c], (Func<double, int, double>)((double r, int i) => Math.Sqrt(r * r + CS_0024_003C_003E8__locals0._003C_003E4__this.imaginaryAll[CS_0024_003C_003E8__locals0.c][i] * CS_0024_003C_003E8__locals0._003C_003E4__this.imaginaryAll[CS_0024_003C_003E8__locals0.c][i]) / (double)(2 * CS_0024_003C_003E8__locals0._003C_003E4__this.epochCount))), dataSize / 2), (Func<double, double>)((double d) => 20.0 * Math.Log10(d))));
			double[] averageA = Enumerable.ToArray<double>(Enumerable.Select<double, double>(Enumerable.Take<double>(Enumerable.Select<double, double>((IEnumerable<double>)(object)realA[CS_0024_003C_003E8__locals0.c], (Func<double, int, double>)((double r, int i) => Math.Sqrt(r * r + CS_0024_003C_003E8__locals0._003C_003E4__this.imaginaryA[CS_0024_003C_003E8__locals0.c][i] * CS_0024_003C_003E8__locals0._003C_003E4__this.imaginaryA[CS_0024_003C_003E8__locals0.c][i]) / (double)CS_0024_003C_003E8__locals0._003C_003E4__this.epochCount)), dataSize / 2), (Func<double, double>)((double d) => 20.0 * Math.Log10(d))));
			double[] averageB = Enumerable.ToArray<double>(Enumerable.Select<double, double>(Enumerable.Take<double>(Enumerable.Select<double, double>((IEnumerable<double>)(object)realB[CS_0024_003C_003E8__locals0.c], (Func<double, int, double>)((double r, int i) => Math.Sqrt(r * r + CS_0024_003C_003E8__locals0._003C_003E4__this.imaginaryB[CS_0024_003C_003E8__locals0.c][i] * CS_0024_003C_003E8__locals0._003C_003E4__this.imaginaryB[CS_0024_003C_003E8__locals0.c][i]) / (double)CS_0024_003C_003E8__locals0._003C_003E4__this.epochCount)), dataSize / 2), (Func<double, double>)((double d) => 20.0 * Math.Log10(d))));
			array2[CS_0024_003C_003E8__locals0.c] = new AverageData(totalAverage, averageA, averageB);
			CS_0024_003C_003E8__locals0.c++;
		}
		return analyzerData.SetAverageData(array2);
	}

	public void Reset()
	{
		realAll = null;
		realA = null;
		realB = null;
		imaginaryAll = null;
		imaginaryA = null;
		imaginaryB = null;
		epochCount = 0;
	}

	private void Initialize(int channels, int epochLength)
	{
		_003C_003Ec__DisplayClass12_0 CS_0024_003C_003E8__locals0 = new _003C_003Ec__DisplayClass12_0();
		CS_0024_003C_003E8__locals0.epochLength = epochLength;
		realAll = new double[channels][];
		realAll = Enumerable.ToArray<double[]>(Enumerable.Select<double[], double[]>((IEnumerable<double[]>)(object)realAll, (Func<double[], double[]>)((double[] _) => (double[])(object)new Double[CS_0024_003C_003E8__locals0.epochLength])));
		realA = new double[channels][];
		realA = Enumerable.ToArray<double[]>(Enumerable.Select<double[], double[]>((IEnumerable<double[]>)(object)realA, (Func<double[], double[]>)((double[] _) => (double[])(object)new Double[CS_0024_003C_003E8__locals0.epochLength])));
		realB = new double[channels][];
		realB = Enumerable.ToArray<double[]>(Enumerable.Select<double[], double[]>((IEnumerable<double[]>)(object)realB, (Func<double[], double[]>)((double[] _) => (double[])(object)new Double[CS_0024_003C_003E8__locals0.epochLength])));
		imaginaryAll = new double[channels][];
		imaginaryAll = Enumerable.ToArray<double[]>(Enumerable.Select<double[], double[]>((IEnumerable<double[]>)(object)imaginaryAll, (Func<double[], double[]>)((double[] _) => (double[])(object)new Double[CS_0024_003C_003E8__locals0.epochLength])));
		imaginaryA = new double[channels][];
		imaginaryA = Enumerable.ToArray<double[]>(Enumerable.Select<double[], double[]>((IEnumerable<double[]>)(object)imaginaryA, (Func<double[], double[]>)((double[] _) => (double[])(object)new Double[CS_0024_003C_003E8__locals0.epochLength])));
		imaginaryB = new double[channels][];
		imaginaryB = Enumerable.ToArray<double[]>(Enumerable.Select<double[], double[]>((IEnumerable<double[]>)(object)imaginaryB, (Func<double[], double[]>)((double[] _) => (double[])(object)new Double[CS_0024_003C_003E8__locals0.epochLength])));
		backgroundNoises = new List<GenericBackgroundNoise>();
		for (int i = 0; i < channels; i++)
		{
			backgroundNoises.Add(new GenericBackgroundNoise(CS_0024_003C_003E8__locals0.epochLength));
		}
	}
}
