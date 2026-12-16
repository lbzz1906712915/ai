using System;
using System.Collections.Generic;
using System.Runtime.CompilerServices;
using System.Threading;
using Demant.Interface.Hardware.Ep.MultiBand;
using Demant.PlatformInternal.EpCore.Data;
using Demant.PlatformInternal.Interface.HardwareControl.Abr;
using Ia.MessageBus;

namespace Demant.PlatformInternal.EpCore.Analyzers.MultiBand;

internal class MultiBandRecordHandler : Object, IRecordSplitterMultiBand
{
	private const int Channels = 4;

	private readonly int epochSampleLength;

	private readonly List<ulong>[] indexes;

	private readonly ISingleMultiBandTest[] tests;

	private readonly object lockTests = (object)new Object();

	private readonly object lockEpochs = (object)new Object();

	private readonly List<SingleMultiBandEpoch> epochs;

	[CompilerGenerated]
	private Action<ISingleMultiBandTest, AnalyzerData> m_NewAnalyzerData;

	public event Action<ISingleMultiBandTest, AnalyzerData> NewAnalyzerData
	{
		[CompilerGenerated]
		add
		{
			Action<ISingleMultiBandTest, AnalyzerData> val = this.m_NewAnalyzerData;
			Action<ISingleMultiBandTest, AnalyzerData> val2;
			do
			{
				val2 = val;
				Action<ISingleMultiBandTest, AnalyzerData> val3 = (Action<ISingleMultiBandTest, AnalyzerData>)(object)Delegate.Combine((Delegate)(object)val2, (Delegate)(object)value);
				val = Interlocked.CompareExchange<Action<ISingleMultiBandTest, AnalyzerData>>(ref this.m_NewAnalyzerData, val3, val2);
			}
			while (val != val2);
		}
		[CompilerGenerated]
		remove
		{
			Action<ISingleMultiBandTest, AnalyzerData> val = this.m_NewAnalyzerData;
			Action<ISingleMultiBandTest, AnalyzerData> val2;
			do
			{
				val2 = val;
				Action<ISingleMultiBandTest, AnalyzerData> val3 = (Action<ISingleMultiBandTest, AnalyzerData>)(object)Delegate.Remove((Delegate)(object)val2, (Delegate)(object)value);
				val = Interlocked.CompareExchange<Action<ISingleMultiBandTest, AnalyzerData>>(ref this.m_NewAnalyzerData, val3, val2);
			}
			while (val != val2);
		}
	}

	public MultiBandRecordHandler(Broker broker, int epochSampleLength)
	{
		//IL_0001: Unknown result type (might be due to invalid IL or missing references)
		//IL_000b: Expected O, but got Unknown
		//IL_000c: Unknown result type (might be due to invalid IL or missing references)
		//IL_0016: Expected O, but got Unknown
		this.epochSampleLength = epochSampleLength;
		tests = new ISingleMultiBandTest[4];
		indexes = new List<ulong>[4];
		for (int i = 0; i < 4; i++)
		{
			indexes[i] = new List<ulong>();
		}
		epochs = new List<SingleMultiBandEpoch>();
		broker.Subscribe<MultiBandIndexes>(NewMultiBandIndexes);
	}

	private void NewMultiBandIndexes(MultiBandIndexes mbi)
	{
		indexes[mbi.Channel].AddRange((IEnumerable<ulong>)(object)mbi.Indexes);
		ISingleMultiBandTest test = tests[mbi.Channel];
		lock (lockEpochs)
		{
			ulong[] array = mbi.Indexes;
			foreach (ulong startIndex in array)
			{
				SingleMultiBandEpoch singleMultiBandEpoch = new SingleMultiBandEpoch(test, startIndex, epochSampleLength);
				singleMultiBandEpoch.NewEpochReady += Epoch_NewEpochReady;
				epochs.Add(singleMultiBandEpoch);
			}
		}
	}

	private void Epoch_NewEpochReady(SingleMultiBandEpoch singleEpoch)
	{
		//IL_001d: Unknown result type (might be due to invalid IL or missing references)
		//IL_0023: Unknown result type (might be due to invalid IL or missing references)
		this.NewAnalyzerData?.Invoke(singleEpoch.Test, new AnalyzerData(null, singleEpoch.EpochData));
		lock (lockEpochs)
		{
			singleEpoch.NewEpochReady -= Epoch_NewEpochReady;
			epochs.Remove(singleEpoch);
		}
	}

	public void SplitIntoEpochs(EegData[] data)
	{
		SingleMultiBandEpoch[] array = epochs.ToArray();
		lock (lockEpochs)
		{
			SingleMultiBandEpoch[] array2 = array;
			for (int i = 0; i < array2.Length; i++)
			{
				array2[i].AddEegData(data);
			}
		}
	}

	public void AddTest(ISingleMultiBandTest test)
	{
		lock (lockTests)
		{
			tests[test.Channel] = test;
		}
	}

	public void RemoveTest(ISingleMultiBandTest test)
	{
		lock (lockTests)
		{
		}
	}
}
