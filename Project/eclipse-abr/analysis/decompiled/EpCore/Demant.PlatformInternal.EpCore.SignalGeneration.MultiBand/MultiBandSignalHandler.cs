using System;
using System.Collections.Generic;
using System.Linq;
using System.Runtime.CompilerServices;
using System.Threading;
using Demant.Interface.Hardware.Definitions;
using Demant.Interface.Hardware.Ep.Definitions;
using Demant.Interface.Hardware.Ep.Settings;
using Demant.PlatformInternal.EpCore.Data;
using Demant.PlatformInternal.Interface.HardwareControl.Abr;
using Demant.PlatformInternal.Tools.SignalTools;
using Ia.MessageBus;

namespace Demant.PlatformInternal.EpCore.SignalGeneration.MultiBand;

public class MultiBandSignalHandler : Object, IMultiBandSignalHandler
{
	[CompilerGenerated]
	private sealed class _003C_003Ec__DisplayClass10_0 : Object
	{
		public double[] tempData;

		internal double _003CGetRawSound_003Eb__0(double d, int idx)
		{
			return d + tempData[idx];
		}
	}

	[CompilerGenerated]
	private sealed class _003C_003Ec__DisplayClass11_0 : Object
	{
		public double gain;

		internal double _003CScaleSignal_003Eb__0(double signal)
		{
			return gain * signal;
		}
	}

	[CompilerGenerated]
	private sealed class _003C_003Ec__DisplayClass7_0 : Object
	{
		public Broker broker;

		public int i;

		public Action<ulong[], Signal> _003C_003E9__0;

		internal void _003C_002Ector_003Eb__0(ulong[] indexes, Signal signal)
		{
			broker.PublishAsync(new MultiBandIndexes(i, (IEnumerable<ulong>)(object)indexes, signal, Ear.Both));
		}
	}

	private readonly SignalProviderFormat signalProviderFormat;

	private readonly Broker broker;

	private readonly SignalStreamProvider[] multiBandSignalProviders;

	private int masterLevel;

	private const int StimuliChannels = 4;

	private const double LevelDecreaseFor4Signals = 12.1;

	private readonly Random random;

	[CompilerGenerated]
	private Action<Signal, double[]> m_StimuliIndexes;

	[field: CompilerGenerated]
	public int SignalLength
	{
		[CompilerGenerated]
		get;
	} = 1024;


	public event Action<Signal, double[]> StimuliIndexes
	{
		[CompilerGenerated]
		add
		{
			Action<Signal, double[]> val = this.m_StimuliIndexes;
			Action<Signal, double[]> val2;
			do
			{
				val2 = val;
				Action<Signal, double[]> val3 = (Action<Signal, double[]>)(object)Delegate.Combine((Delegate)(object)val2, (Delegate)(object)value);
				val = Interlocked.CompareExchange<Action<Signal, double[]>>(ref this.m_StimuliIndexes, val3, val2);
			}
			while (val != val2);
		}
		[CompilerGenerated]
		remove
		{
			Action<Signal, double[]> val = this.m_StimuliIndexes;
			Action<Signal, double[]> val2;
			do
			{
				val2 = val;
				Action<Signal, double[]> val3 = (Action<Signal, double[]>)(object)Delegate.Remove((Delegate)(object)val2, (Delegate)(object)value);
				val = Interlocked.CompareExchange<Action<Signal, double[]>>(ref this.m_StimuliIndexes, val3, val2);
			}
			while (val != val2);
		}
	}

	public MultiBandSignalHandler(SignalProviderFormat signalProviderFormat, Broker broker)
	{
		//IL_00d3: Unknown result type (might be due to invalid IL or missing references)
		//IL_00dd: Expected O, but got Unknown
		_003C_003Ec__DisplayClass7_0 CS_0024_003C_003E8__locals0 = new _003C_003Ec__DisplayClass7_0
		{
			broker = broker
		};
		((Object)this)._002Ector();
		this.signalProviderFormat = signalProviderFormat;
		this.broker = CS_0024_003C_003E8__locals0.broker;
		multiBandSignalProviders = new SignalStreamProvider[4];
		CS_0024_003C_003E8__locals0.i = 0;
		while (CS_0024_003C_003E8__locals0.i < 4)
		{
			multiBandSignalProviders[CS_0024_003C_003E8__locals0.i] = new SignalStreamProvider(new Signal(StimulusType.NoStimulus, 0.0, 0, 0, TransducerType.Undefined), 0, alternatingStimuli: true, this.signalProviderFormat);
			multiBandSignalProviders[CS_0024_003C_003E8__locals0.i].StimuliIndexes += delegate(ulong[] indexes, Signal signal)
			{
				CS_0024_003C_003E8__locals0.broker.PublishAsync(new MultiBandIndexes(CS_0024_003C_003E8__locals0.i, (IEnumerable<ulong>)(object)indexes, signal, Ear.Both));
			};
			CS_0024_003C_003E8__locals0.i++;
		}
		masterLevel = 0;
		random = new Random(1234567890);
	}

	private void MultiBandSignalHandler_StimuliIndexes(ulong[] arg1, Signal arg2)
	{
		//IL_0000: Unknown result type (might be due to invalid IL or missing references)
		throw new NotImplementedException();
	}

	public byte[] GetSound(int bufferSize, uint requestBuffer = 0u)
	{
		return SignalProviderTools.CreateByteArray(GetRawSound(bufferSize), signalProviderFormat);
	}

	public double[] GetRawSound(int bufferSize)
	{
		if (!Enumerable.Any<SignalStreamProvider>((IEnumerable<SignalStreamProvider>)(object)multiBandSignalProviders))
		{
			return Enumerable.ToArray<double>(Enumerable.Repeat<double>(0.0, bufferSize));
		}
		double[] buffer = multiBandSignalProviders[0].GetBuffer(bufferSize);
		buffer = ScaleSignal(buffer, 12.1 + (double)masterLevel - (double)multiBandSignalProviders[0].Signal.Level);
		for (int i = 1; i < multiBandSignalProviders.Length; i++)
		{
			_003C_003Ec__DisplayClass10_0 CS_0024_003C_003E8__locals0 = new _003C_003Ec__DisplayClass10_0();
			CS_0024_003C_003E8__locals0.tempData = multiBandSignalProviders[i].GetBuffer(bufferSize);
			CS_0024_003C_003E8__locals0.tempData = ScaleSignal(CS_0024_003C_003E8__locals0.tempData, 12.1 + (double)masterLevel - (double)multiBandSignalProviders[i].Signal.Level);
			buffer = Enumerable.ToArray<double>(Enumerable.Select<double, double>((IEnumerable<double>)(object)buffer, (Func<double, int, double>)((double d, int idx) => d + CS_0024_003C_003E8__locals0.tempData[idx])));
		}
		return buffer;
	}

	private double[] ScaleSignal(double[] rawSignal, double dBLevelChange)
	{
		_003C_003Ec__DisplayClass11_0 CS_0024_003C_003E8__locals0 = new _003C_003Ec__DisplayClass11_0();
		CS_0024_003C_003E8__locals0.gain = Math.Pow(10.0, (0.0 - dBLevelChange) / 20.0);
		return Enumerable.ToArray<double>(Enumerable.Select<double, double>((IEnumerable<double>)(object)rawSignal, (Func<double, double>)((double signal) => CS_0024_003C_003E8__locals0.gain * signal)));
	}

	public bool SetNewSignal(Signal signal, bool alternating = false)
	{
		int num = ProviderIndex(signal.Frequency);
		multiBandSignalProviders[num].SetSignal(signal);
		multiBandSignalProviders[num].Start();
		UpdateMasterLevel();
		return true;
	}

	private void UpdateMasterLevel()
	{
		int num = 60;
		int num2 = Enumerable.Max<Signal>((IEnumerable<Signal>)(object)Signals(), (Func<Signal, int>)((Signal s) => s.Level));
		int num3 = Enumerable.Min<Signal>((IEnumerable<Signal>)(object)Signals(), (Func<Signal, int>)((Signal s) => s.Level));
		if (masterLevel > num2 && masterLevel - num3 > num)
		{
			masterLevel = num2;
		}
		if (masterLevel < num2)
		{
			masterLevel = num2;
		}
	}

	public Signal[] Signals()
	{
		return Enumerable.ToArray<Signal>(Enumerable.Where<Signal>(Enumerable.Select<SignalStreamProvider, Signal>((IEnumerable<SignalStreamProvider>)(object)multiBandSignalProviders, (Func<SignalStreamProvider, Signal>)((SignalStreamProvider d) => d.Signal)), (Func<Signal, bool>)((Signal s) => s.StimulusType != StimulusType.NoStimulus)));
	}

	public int GetMasterLevel()
	{
		return masterLevel;
	}

	private int ProviderIndex(int frequency)
	{
		//IL_004c: Unknown result type (might be due to invalid IL or missing references)
		return frequency switch
		{
			500 => 0, 
			1000 => 1, 
			2000 => 2, 
			4000 => 3, 
			_ => throw new ArgumentOutOfRangeException(String.Format("The frequency {0} is not supported for the Multi Band measurement", (object)frequency)), 
		};
	}
}
