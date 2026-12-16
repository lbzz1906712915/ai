using System;
using System.Runtime.CompilerServices;
using System.Threading;
using Demant.PlatformInternal.Interface.HardwareControl.Abr;

namespace Demant.PlatformInternal.EpCore.Analyzers.RecordHandlers;

internal class RecordHandlerSimple : Object, IRecordHandler
{
	[CompilerGenerated]
	private Action<EegData[]> m_NewData;

	[field: CompilerGenerated]
	public int SampleLength
	{
		[CompilerGenerated]
		get;
		[CompilerGenerated]
		set;
	}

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

	public void Reset()
	{
	}

	public void AddNewData(EegData[] eegDatas)
	{
		this.NewData?.Invoke(eegDatas);
	}
}
