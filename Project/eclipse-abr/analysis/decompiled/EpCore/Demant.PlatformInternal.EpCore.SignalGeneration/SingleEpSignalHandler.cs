using System;
using System.Collections.Generic;
using System.Linq;
using System.Runtime.CompilerServices;
using System.Threading;
using Demant.Interface.Hardware.Definitions;
using Demant.Interface.Hardware.Ep.Settings;
using Demant.PlatformInternal.EpCore.Data;
using Demant.PlatformInternal.Interface.HardwareControl.Abr;
using Demant.PlatformInternal.Tools.SignalTools;
using Ia.MessageBus;

namespace Demant.PlatformInternal.EpCore.SignalGeneration;

public class SingleEpSignalHandler : Object, IMultiBandSignalHandler
{
	[CompilerGenerated]
	private sealed class _003C_003Ec__DisplayClass9_0 : Object
	{
		public double gain;

		internal double _003CScaleSignal_003Eb__0(double signal)
		{
			return gain * signal;
		}
	}

	private SignalProviderFormat signalProviderFormat;

	private readonly Broker broker;

	private SignalStreamProvider singleSignalProviders;

	private int masterLevel;

	private readonly Random random;

	private List<double> samples = new List<double>();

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

	public SingleEpSignalHandler(SignalProviderFormat signalProviderFormat, Broker broker)
	{
		//IL_0037: Unknown result type (might be due to invalid IL or missing references)
		//IL_0041: Expected O, but got Unknown
		this.signalProviderFormat = signalProviderFormat;
		this.broker = broker;
		masterLevel = 0;
		random = new Random(1234567890);
	}

	public byte[] GetSound(int bufferSize, uint requestBuffer)
	{
		return SignalProviderTools.CreateByteArray(GetRawSound(bufferSize / 2), signalProviderFormat);
	}

	public double[] GetRawSound(int bufferSize)
	{
		if (singleSignalProviders == null)
		{
			return Enumerable.ToArray<double>(Enumerable.Repeat<double>(0.0, bufferSize));
		}
		return ScaleSignal(singleSignalProviders.GetBuffer(bufferSize), 3.0);
	}

	private double[] ScaleSignal(double[] rawSignal, double dBLevelChange)
	{
		_003C_003Ec__DisplayClass9_0 CS_0024_003C_003E8__locals0 = new _003C_003Ec__DisplayClass9_0();
		CS_0024_003C_003E8__locals0.gain = Math.Pow(10.0, (0.0 - dBLevelChange) / 20.0);
		return Enumerable.ToArray<double>(Enumerable.Select<double, double>((IEnumerable<double>)(object)rawSignal, (Func<double, double>)((double signal) => CS_0024_003C_003E8__locals0.gain * signal)));
	}

	public bool SetNewSignal(Signal signal, bool alternating)
	{
		if (singleSignalProviders == null)
		{
			singleSignalProviders = new SignalStreamProvider(signal, 0, alternating, signalProviderFormat, 0.0);
			singleSignalProviders.StimuliIndexes += [CompilerGenerated] (ulong[] indexes, Signal signal) =>
			{
				broker.PublishAsync(new MultiBandIndexes(0, (IEnumerable<ulong>)(object)indexes, signal, Ear.Both));
			};
			singleSignalProviders.Start();
		}
		else
		{
			singleSignalProviders.SetSignal(signal);
		}
		return true;
	}

	public Signal[] Signals()
	{
		return new Signal[1] { singleSignalProviders.Signal };
	}

	public int GetMasterLevel()
	{
		return masterLevel;
	}
}
