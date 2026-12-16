using System;
using System.Runtime.CompilerServices;
using System.Threading;
using Demant.Interface.Hardware.Assr.Data;
using Demant.Interface.Hardware.Definitions;
using Demant.Interface.Hardware.Ep.Definitions;
using Demant.Interface.Hardware.Ep.MultiBand;
using Demant.Interface.Hardware.Ep.Settings;

namespace Demant.PlatformInternal.EpCore.MultiBand;

internal class SingleMultiBandTest : Object, ISingleMultiBandTest
{
	[CompilerGenerated]
	private Action<Response> m_Started;

	[CompilerGenerated]
	private Action<Response> m_NewData;

	[CompilerGenerated]
	private Action<Response> m_Ended;

	[CompilerGenerated]
	private Action<RejectionReason> m_DataRejected;

	public static SingleMultiBandTest Default => new SingleMultiBandTest(new MultiBandTestSettings(new Signal(StimulusType.CeChirp, 90.0, 5, 40, TransducerType.IP30ABR), Ear.Left));

	[field: CompilerGenerated]
	public MultiBandTestSettings Settings
	{
		[CompilerGenerated]
		get;
	}

	[field: CompilerGenerated]
	public int Channel
	{
		[CompilerGenerated]
		get;
	}

	public event Action<Response> Started
	{
		[CompilerGenerated]
		add
		{
			Action<Response> val = this.m_Started;
			Action<Response> val2;
			do
			{
				val2 = val;
				Action<Response> val3 = (Action<Response>)(object)Delegate.Combine((Delegate)(object)val2, (Delegate)(object)value);
				val = Interlocked.CompareExchange<Action<Response>>(ref this.m_Started, val3, val2);
			}
			while (val != val2);
		}
		[CompilerGenerated]
		remove
		{
			Action<Response> val = this.m_Started;
			Action<Response> val2;
			do
			{
				val2 = val;
				Action<Response> val3 = (Action<Response>)(object)Delegate.Remove((Delegate)(object)val2, (Delegate)(object)value);
				val = Interlocked.CompareExchange<Action<Response>>(ref this.m_Started, val3, val2);
			}
			while (val != val2);
		}
	}

	public event Action<Response> NewData
	{
		[CompilerGenerated]
		add
		{
			Action<Response> val = this.m_NewData;
			Action<Response> val2;
			do
			{
				val2 = val;
				Action<Response> val3 = (Action<Response>)(object)Delegate.Combine((Delegate)(object)val2, (Delegate)(object)value);
				val = Interlocked.CompareExchange<Action<Response>>(ref this.m_NewData, val3, val2);
			}
			while (val != val2);
		}
		[CompilerGenerated]
		remove
		{
			Action<Response> val = this.m_NewData;
			Action<Response> val2;
			do
			{
				val2 = val;
				Action<Response> val3 = (Action<Response>)(object)Delegate.Remove((Delegate)(object)val2, (Delegate)(object)value);
				val = Interlocked.CompareExchange<Action<Response>>(ref this.m_NewData, val3, val2);
			}
			while (val != val2);
		}
	}

	public event Action<Response> Ended
	{
		[CompilerGenerated]
		add
		{
			Action<Response> val = this.m_Ended;
			Action<Response> val2;
			do
			{
				val2 = val;
				Action<Response> val3 = (Action<Response>)(object)Delegate.Combine((Delegate)(object)val2, (Delegate)(object)value);
				val = Interlocked.CompareExchange<Action<Response>>(ref this.m_Ended, val3, val2);
			}
			while (val != val2);
		}
		[CompilerGenerated]
		remove
		{
			Action<Response> val = this.m_Ended;
			Action<Response> val2;
			do
			{
				val2 = val;
				Action<Response> val3 = (Action<Response>)(object)Delegate.Remove((Delegate)(object)val2, (Delegate)(object)value);
				val = Interlocked.CompareExchange<Action<Response>>(ref this.m_Ended, val3, val2);
			}
			while (val != val2);
		}
	}

	public event Action<RejectionReason> DataRejected
	{
		[CompilerGenerated]
		add
		{
			Action<RejectionReason> val = this.m_DataRejected;
			Action<RejectionReason> val2;
			do
			{
				val2 = val;
				Action<RejectionReason> val3 = (Action<RejectionReason>)(object)Delegate.Combine((Delegate)(object)val2, (Delegate)(object)value);
				val = Interlocked.CompareExchange<Action<RejectionReason>>(ref this.m_DataRejected, val3, val2);
			}
			while (val != val2);
		}
		[CompilerGenerated]
		remove
		{
			Action<RejectionReason> val = this.m_DataRejected;
			Action<RejectionReason> val2;
			do
			{
				val2 = val;
				Action<RejectionReason> val3 = (Action<RejectionReason>)(object)Delegate.Remove((Delegate)(object)val2, (Delegate)(object)value);
				val = Interlocked.CompareExchange<Action<RejectionReason>>(ref this.m_DataRejected, val3, val2);
			}
			while (val != val2);
		}
	}

	public SingleMultiBandTest(MultiBandTestSettings settings)
	{
		Settings = settings;
		Channel = FindChannel(settings.Signal.Frequency);
	}

	public static void Start(ISingleMultiBandTest test)
	{
		(test as SingleMultiBandTest)?.Start();
	}

	public static void Stop(ISingleMultiBandTest test)
	{
		(test as SingleMultiBandTest)?.Stop();
	}

	private void Start()
	{
	}

	private void Stop()
	{
	}

	private static int FindChannel(int frequency)
	{
		return frequency switch
		{
			500 => 0, 
			1000 => 1, 
			2000 => 2, 
			4000 => 3, 
			_ => 1, 
		};
	}
}
