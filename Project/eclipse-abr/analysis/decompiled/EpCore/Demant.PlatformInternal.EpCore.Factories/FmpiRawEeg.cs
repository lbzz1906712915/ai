using System;
using System.Runtime.CompilerServices;
using System.Threading;
using Demant.Interface.Hardware.Auxiliary.PreAmplifier.Definitions;
using Demant.Interface.Hardware.Ep.Definitions;
using Demant.PlatformInternal.Interface.HardwareControl.Abr;

namespace Demant.PlatformInternal.EpCore.Factories;

internal class FmpiRawEeg : Object, IRawEeg
{
	[CompilerGenerated]
	private Action<EegData[]> m_NewData;

	public event Action<EegData[]> NewData
	{
		[CompilerGenerated]
		add
		{
			Action<EegData[]> val = this.m_NewData;
			Action<EegData[]> val2;
			do
			{
				val2 = val;
				Action<EegData[]> val3 = (Action<EegData[]>)(object)Delegate.Combine((Delegate)(object)val2, (Delegate)(object)value);
				val = Interlocked.CompareExchange<Action<EegData[]>>(ref this.m_NewData, val3, val2);
			}
			while (val != val2);
		}
		[CompilerGenerated]
		remove
		{
			Action<EegData[]> val = this.m_NewData;
			Action<EegData[]> val2;
			do
			{
				val2 = val;
				Action<EegData[]> val3 = (Action<EegData[]>)(object)Delegate.Remove((Delegate)(object)val2, (Delegate)(object)value);
				val = Interlocked.CompareExchange<Action<EegData[]>>(ref this.m_NewData, val3, val2);
			}
			while (val != val2);
		}
	}

	public void Start(Nullable<PreAmplifierChannel> preAmplifierChannels, PreAmplifierGain[] preAmplifierGains)
	{
		//IL_0000: Unknown result type (might be due to invalid IL or missing references)
		throw new NotImplementedException();
	}

	public void Stop()
	{
		//IL_0000: Unknown result type (might be due to invalid IL or missing references)
		throw new NotImplementedException();
	}

	public void AddEpoch(double[] ipsi, double[] contra)
	{
		//IL_000d: Unknown result type (might be due to invalid IL or missing references)
		//IL_0013: Unknown result type (might be due to invalid IL or missing references)
		//IL_0016: Unknown result type (might be due to invalid IL or missing references)
		//IL_001b: Unknown result type (might be due to invalid IL or missing references)
		//IL_0021: Unknown result type (might be due to invalid IL or missing references)
		//IL_002a: Unknown result type (might be due to invalid IL or missing references)
		//IL_0030: Unknown result type (might be due to invalid IL or missing references)
		//IL_0034: Unknown result type (might be due to invalid IL or missing references)
		//IL_003a: Unknown result type (might be due to invalid IL or missing references)
		//IL_0052: Unknown result type (might be due to invalid IL or missing references)
		//IL_0058: Unknown result type (might be due to invalid IL or missing references)
		//IL_005b: Unknown result type (might be due to invalid IL or missing references)
		//IL_0060: Unknown result type (might be due to invalid IL or missing references)
		//IL_0066: Unknown result type (might be due to invalid IL or missing references)
		//IL_006f: Unknown result type (might be due to invalid IL or missing references)
		//IL_0075: Unknown result type (might be due to invalid IL or missing references)
		//IL_0079: Unknown result type (might be due to invalid IL or missing references)
		//IL_007f: Unknown result type (might be due to invalid IL or missing references)
		double[] data = ipsi;
		Nullable<bool> rejected = default(Nullable<bool>);
		rejected._002Ector(false);
		EegData eegData = new EegData(null, default(Nullable<ulong>), data, rejected);
		data = contra;
		rejected._002Ector(false);
		EegData eegData2 = new EegData(null, default(Nullable<ulong>), data, rejected);
		this.NewData?.Invoke(new EegData[2] { eegData, eegData2 });
	}
}
