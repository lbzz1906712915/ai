using System;
using System.Collections.Generic;
using System.Linq;
using System.Runtime.CompilerServices;
using System.Threading;
using System.Threading.Tasks;
using Demant.Interface.Hardware.Ep.Definitions;
using Demant.Interface.Hardware.Ep.Settings;
using Demant.PlatformInternal.EpCore.MathTools;
using Demant.PlatformInternal.Tools.SignalTools;

namespace Demant.PlatformInternal.EpCore.SignalGeneration;

internal class SignalStreamProvider : Object
{
	[CompilerGenerated]
	private sealed class _003C_003Ec__DisplayClass30_0 : Object
	{
		public double bufferScale;

		internal double _003CCreateBuffer_003Eb__0(double d)
		{
			return d * bufferScale;
		}
	}

	[CompilerGenerated]
	private sealed class _003C_003Ec__DisplayClass36_0 : Object
	{
		public double bufferScale;

		internal double _003CGetSingleChirpBuffer_003Eb__0(double d)
		{
			return d * bufferScale;
		}
	}

	[CompilerGenerated]
	private sealed class _003C_003Ec__DisplayClass38_0 : Object
	{
		public int samples;

		internal double _003CCreateRaisedCosine_003Eb__0(double _, int i)
		{
			return (1.0 + Math.Cos((double)(i - samples) * Math.PI / (double)samples)) / 2.0;
		}
	}

	private const int SampleRate = 48000;

	private const int SampleLength = 8192;

	private const int BufferLength = 16384;

	private readonly double randomInterval = 0.67;

	private const int RaisedCosineFilterLength = 48;

	private const int bufferDepth = 3;

	private readonly bool alternatingStimuli;

	private readonly SignalProviderFormat format;

	private readonly UniformDistribution uniformDistribution;

	private int minSampleDistance;

	private int maxSampleDistance;

	private readonly double[][] nextBuffer;

	private double[] currentBuffer;

	private double[] singleChirp;

	private int currentSample;

	private int position;

	private int bufferCounter;

	private bool isAlternating;

	private object signalLockObject = (object)new Object();

	[CompilerGenerated]
	private Action<ulong[], Signal> m_StimuliIndexes;

	[field: CompilerGenerated]
	public Signal Signal
	{
		[CompilerGenerated]
		get;
		[CompilerGenerated]
		private set;
	}

	[field: CompilerGenerated]
	public bool Running
	{
		[CompilerGenerated]
		get;
		[CompilerGenerated]
		private set;
	}

	public event Action<ulong[], Signal> StimuliIndexes
	{
		[CompilerGenerated]
		add
		{
			Action<ulong[], Signal> val = this.m_StimuliIndexes;
			Action<ulong[], Signal> val2;
			do
			{
				val2 = val;
				Action<ulong[], Signal> val3 = (Action<ulong[], Signal>)(object)Delegate.Combine((Delegate)(object)val2, (Delegate)(object)value);
				val = Interlocked.CompareExchange<Action<ulong[], Signal>>(ref this.m_StimuliIndexes, val3, val2);
			}
			while (val != val2);
		}
		[CompilerGenerated]
		remove
		{
			Action<ulong[], Signal> val = this.m_StimuliIndexes;
			Action<ulong[], Signal> val2;
			do
			{
				val2 = val;
				Action<ulong[], Signal> val3 = (Action<ulong[], Signal>)(object)Delegate.Remove((Delegate)(object)val2, (Delegate)(object)value);
				val = Interlocked.CompareExchange<Action<ulong[], Signal>>(ref this.m_StimuliIndexes, val3, val2);
			}
			while (val != val2);
		}
	}

	public SignalStreamProvider(Signal signal, int seed, bool alternatingStimuli, SignalProviderFormat format, double jitterFactor = 0.67)
	{
		//IL_0010: Unknown result type (might be due to invalid IL or missing references)
		//IL_001a: Expected O, but got Unknown
		Signal = signal;
		this.alternatingStimuli = alternatingStimuli;
		this.format = format;
		isAlternating = !alternatingStimuli;
		uniformDistribution = new UniformDistribution(seed);
		singleChirp = CreateSingleStimuli();
		randomInterval = jitterFactor;
		minSampleDistance = (int)(48000.0 / signal.StimulusRate * (1.0 - randomInterval));
		maxSampleDistance = (int)(48000.0 / signal.StimulusRate * (1.0 + randomInterval));
		currentSample = 0;
		position = 0;
		nextBuffer = new double[3][];
		for (int i = 0; i < 3; i++)
		{
			nextBuffer[i] = (double[])(object)new Double[16384];
		}
		bufferCounter = 0;
	}

	public void Start()
	{
		Running = true;
		CreateBuffer();
		CreateBuffer();
		currentBuffer = Enumerable.ToArray<double>((IEnumerable<double>)(object)nextBuffer[0]);
		CreateBuffer();
	}

	public void SetSignal(Signal signal)
	{
		lock (signalLockObject)
		{
			Signal = signal;
			minSampleDistance = (int)(48000.0 / signal.StimulusRate * (1.0 - randomInterval));
			maxSampleDistance = (int)(48000.0 / signal.StimulusRate * (1.0 + randomInterval));
			singleChirp = (singleChirp = CreateSingleStimuli());
		}
	}

	private void CreateBuffer()
	{
		_003C_003Ec__DisplayClass30_0 CS_0024_003C_003E8__locals0 = new _003C_003Ec__DisplayClass30_0();
		nextBuffer[0] = Enumerable.ToArray<double>((IEnumerable<double>)(object)nextBuffer[1]);
		double num = Math.Max(Enumerable.Max((IEnumerable<double>)(object)nextBuffer[0]), Math.Abs(Enumerable.Min((IEnumerable<double>)(object)nextBuffer[0])));
		CS_0024_003C_003E8__locals0.bufferScale = FormatScale() / num;
		nextBuffer[0] = Enumerable.ToArray<double>(Enumerable.Select<double, double>((IEnumerable<double>)(object)nextBuffer[0], (Func<double, double>)((double d) => d * CS_0024_003C_003E8__locals0.bufferScale)));
		nextBuffer[1] = Enumerable.ToArray<double>((IEnumerable<double>)(object)nextBuffer[2]);
		nextBuffer[2] = (double[])(object)new Double[16384];
		List<ulong> val = new List<ulong>();
		int num2 = 1;
		lock (signalLockObject)
		{
			while (currentSample < 16384)
			{
				if (alternatingStimuli)
				{
					num2 = ((!isAlternating) ? 1 : (-1));
					isAlternating = !isAlternating;
				}
				val.Add((ulong)(4000 + num2 * (currentSample + bufferCounter * 16384)));
				int num3 = Math.Min(8192, 16384 - currentSample);
				for (int i = 0; i < num3; i++)
				{
					ref double reference = ref nextBuffer[1][i + currentSample];
					reference += (double)num2 * singleChirp[i];
				}
				if (num3 < 8192)
				{
					for (int j = num3; j < 8192; j++)
					{
						ref double reference2 = ref nextBuffer[2][j - num3];
						reference2 += (double)num2 * singleChirp[j];
					}
				}
				currentSample += NextChirpDistance();
			}
		}
		bufferCounter++;
		currentSample -= 16384;
		this.StimuliIndexes?.Invoke(val.ToArray(), Signal);
	}

	private double FormatScale()
	{
		//IL_0044: Unknown result type (might be due to invalid IL or missing references)
		return format switch
		{
			SignalProviderFormat.Fixed32 => 2147483647, 
			SignalProviderFormat.Float32 => 1, 
			SignalProviderFormat.Fixed16 => 32767, 
			_ => throw new ArgumentOutOfRangeException(String.Format("Unknown format: {0}", (object)format)), 
		};
	}

	private double[] CreateSingleStimuli()
	{
		//IL_0097: Unknown result type (might be due to invalid IL or missing references)
		//IL_00f4: Unknown result type (might be due to invalid IL or missing references)
		//IL_009d: Unknown result type (might be due to invalid IL or missing references)
		//IL_00a3: Unknown result type (might be due to invalid IL or missing references)
		//IL_00b2: Unknown result type (might be due to invalid IL or missing references)
		//IL_00b8: Unknown result type (might be due to invalid IL or missing references)
		//IL_00be: Unknown result type (might be due to invalid IL or missing references)
		//IL_00c4: Unknown result type (might be due to invalid IL or missing references)
		//IL_00dc: Unknown result type (might be due to invalid IL or missing references)
		//IL_00e2: Unknown result type (might be due to invalid IL or missing references)
		//IL_00e8: Unknown result type (might be due to invalid IL or missing references)
		//IL_00ee: Unknown result type (might be due to invalid IL or missing references)
		return Signal.StimulusType switch
		{
			StimulusType.Burst => CreateSingleToneBurst(), 
			StimulusType.NoStimulus => singleChirp = Enumerable.ToArray<double>(Enumerable.Repeat<double>(0.0, 8192)), 
			StimulusType.PureTone => throw new NotImplementedException(), 
			StimulusType.WhiteNoise => throw new NotImplementedException(), 
			StimulusType.Speech => throw new NotImplementedException(), 
			StimulusType.Click => CreateSingleChirp(), 
			StimulusType.Ch1 => throw new NotImplementedException(), 
			StimulusType.AbrMonitor => throw new NotImplementedException(), 
			StimulusType.Digital1 => throw new NotImplementedException(), 
			StimulusType.Digital2 => throw new NotImplementedException(), 
			StimulusType.CeChirp => CreateSingleChirp(), 
			StimulusType.CeNbChirp => CreateSingleChirp(), 
			StimulusType.WaveFile => throw new NotImplementedException(), 
			StimulusType.BandLimitedClick => throw new NotImplementedException(), 
			StimulusType.NbNoise => throw new NotImplementedException(), 
			StimulusType.PseudoNoise => throw new NotImplementedException(), 
			_ => throw new NotImplementedException(), 
		};
	}

	private double[] CreateSingleToneBurst()
	{
		return new ToneBurstGenerator().GenerateToneBurst(8192, Signal.Frequency, Signal.SignalDescriptor.NumberOfSineWaves, Signal.SignalDescriptor.RiseFall, Signal.SignalDescriptor.BurstWindowType);
	}

	private double[] CreateSingleChirp()
	{
		OctaveFrequencySpan octaveFrequencySpan = SignalProviderTools.GetOctaveFrequencySpan(Signal.StimulusType, Signal.Frequency);
		bool isChirp = Signal.StimulusType != StimulusType.Click;
		double[] array = Enumerable.ToArray<double>((IEnumerable<double>)(object)new CeChirpGenerator().GenerateChirp(1, 8192, octaveFrequencySpan, isChirp, isAlternating: false, Signal.Level));
		double[] array2 = Enumerable.ToArray<double>(Enumerable.Concat<double>(Enumerable.Take<double>(Enumerable.Skip<double>((IEnumerable<double>)(object)array, 4096), 4096), Enumerable.Take<double>((IEnumerable<double>)(object)array, 4096)));
		double[] array3 = CreateRaisedCosine(48);
		for (int i = 0; i < 48; i++)
		{
			array2[i] *= array3[i];
			array2[8192 - i - 1] *= array3[i];
		}
		return array2;
	}

	public double[] GetBuffer(int length)
	{
		//IL_006f: Unknown result type (might be due to invalid IL or missing references)
		//IL_0079: Expected O, but got Unknown
		if (!Running)
		{
			return (double[])(object)new Double[length];
		}
		double[] array = (double[])(object)new Double[length];
		try
		{
			array = Enumerable.ToArray<double>(Enumerable.Take<double>(Enumerable.Skip<double>((IEnumerable<double>)(object)currentBuffer, position), length));
			position += length;
			if (position == 16384)
			{
				position = 0;
				currentBuffer = Enumerable.ToArray<double>((IEnumerable<double>)(object)nextBuffer[0]);
				Task.Run(new Action(CreateBuffer));
			}
		}
		catch (Exception)
		{
			return (double[])(object)new Double[length];
		}
		return array;
	}

	public double[] GetSingleChirpBuffer()
	{
		_003C_003Ec__DisplayClass36_0 CS_0024_003C_003E8__locals0 = new _003C_003Ec__DisplayClass36_0();
		if (!Running)
		{
			return (double[])(object)new Double[8192];
		}
		double num = Math.Max(Enumerable.Max((IEnumerable<double>)(object)singleChirp), Math.Abs(Enumerable.Min((IEnumerable<double>)(object)singleChirp)));
		CS_0024_003C_003E8__locals0.bufferScale = FormatScale() / num;
		return Enumerable.ToArray<double>(Enumerable.Select<double, double>((IEnumerable<double>)(object)singleChirp, (Func<double, double>)((double d) => d * CS_0024_003C_003E8__locals0.bufferScale)));
	}

	private int NextChirpDistance()
	{
		return (int)(uniformDistribution.NextDouble() * (double)(maxSampleDistance - minSampleDistance) + (double)minSampleDistance);
	}

	private static double[] CreateRaisedCosine(int samples)
	{
		_003C_003Ec__DisplayClass38_0 CS_0024_003C_003E8__locals0 = new _003C_003Ec__DisplayClass38_0();
		CS_0024_003C_003E8__locals0.samples = samples;
		return Enumerable.ToArray<double>(Enumerable.Select<double, double>((IEnumerable<double>)(object)new Double[CS_0024_003C_003E8__locals0.samples], (Func<double, int, double>)((double _, int i) => (1.0 + Math.Cos((double)(i - CS_0024_003C_003E8__locals0.samples) * Math.PI / (double)CS_0024_003C_003E8__locals0.samples)) / 2.0)));
	}
}
