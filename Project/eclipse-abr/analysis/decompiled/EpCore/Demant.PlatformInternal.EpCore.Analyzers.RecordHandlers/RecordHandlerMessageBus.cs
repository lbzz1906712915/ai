using System;
using System.Collections.Generic;
using System.Runtime.CompilerServices;
using System.Threading;
using Demant.Interface.Hardware.Ep.Settings;
using Demant.PlatformInternal.EpCore.Data;
using Demant.PlatformInternal.Interface.HardwareControl.Abr;
using Ia.MessageBus;

namespace Demant.PlatformInternal.EpCore.Analyzers.RecordHandlers;

internal class RecordHandlerMessageBus : Object, IRecordHandler
{
	private readonly object lockTest = (object)new Object();

	private readonly object lockEpochs = (object)new Object();

	private readonly List<SingleEpEpoch> epochs;

	private readonly Signal signal;

	[CompilerGenerated]
	private Action<EegData[]> m_NewData;

	[field: CompilerGenerated]
	public int SampleLength
	{
		[CompilerGenerated]
		get;
		[CompilerGenerated]
		set;
	} = 1000;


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

	public RecordHandlerMessageBus(Broker broker, Signal signal, int sampleLength)
	{
		//IL_0001: Unknown result type (might be due to invalid IL or missing references)
		//IL_000b: Expected O, but got Unknown
		//IL_000c: Unknown result type (might be due to invalid IL or missing references)
		//IL_0016: Expected O, but got Unknown
		epochs = new List<SingleEpEpoch>();
		this.signal = signal;
		broker.Subscribe<MultiBandIndexes>(NewMultiBandIndexes);
		SampleLength = sampleLength;
	}

	public void Reset()
	{
		ResetEpochs();
	}

	private void NewMultiBandIndexes(MultiBandIndexes mbi)
	{
		lock (lockEpochs)
		{
			ulong[] indexes = mbi.Indexes;
			for (int i = 0; i < indexes.Length; i++)
			{
				SingleEpEpoch singleEpEpoch = new SingleEpEpoch(indexes[i], SampleLength);
				singleEpEpoch.NewEpochReady += Epoch_NewEpochReady;
				epochs.Add(singleEpEpoch);
			}
		}
	}

	private void Epoch_NewEpochReady(SingleEpEpoch singleEpoch)
	{
		this.NewData?.Invoke(singleEpoch.EpochData);
		lock (lockEpochs)
		{
			singleEpoch.NewEpochReady -= Epoch_NewEpochReady;
			epochs.Remove(singleEpoch);
		}
	}

	public void AddNewData(EegData[] data)
	{
		SingleEpEpoch[] array = epochs.ToArray();
		lock (lockEpochs)
		{
			SingleEpEpoch[] array2 = array;
			for (int i = 0; i < array2.Length; i++)
			{
				array2[i].AddEegData(data);
			}
		}
	}

	private void ResetEpochs()
	{
		//IL_0017: Unknown result type (might be due to invalid IL or missing references)
		//IL_001c: Unknown result type (might be due to invalid IL or missing references)
		lock (lockEpochs)
		{
			Enumerator<SingleEpEpoch> enumerator = epochs.GetEnumerator();
			try
			{
				while (enumerator.MoveNext())
				{
					enumerator.Current.NewEpochReady -= Epoch_NewEpochReady;
				}
			}
			finally
			{
				((IDisposable)enumerator).Dispose();
			}
			epochs.Clear();
		}
	}
}
