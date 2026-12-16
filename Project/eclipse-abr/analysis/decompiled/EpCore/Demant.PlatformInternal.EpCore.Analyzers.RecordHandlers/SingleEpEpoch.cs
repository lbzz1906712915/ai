using System;
using System.Collections.Generic;
using System.Linq;
using System.Runtime.CompilerServices;
using System.Threading;
using Demant.Interface.Hardware.Auxiliary.PreAmplifier.Definitions;
using Demant.PlatformInternal.Interface.HardwareControl.Abr;

namespace Demant.PlatformInternal.EpCore.Analyzers.RecordHandlers;

internal class SingleEpEpoch : Object
{
	private readonly ulong startIndex;

	private readonly int length;

	[CompilerGenerated]
	private Action<SingleEpEpoch> m_NewEpochReady;

	[field: CompilerGenerated]
	public EegData[] EpochData
	{
		[CompilerGenerated]
		get;
		[CompilerGenerated]
		private set;
	}

	public event Action<SingleEpEpoch> NewEpochReady
	{
		[CompilerGenerated]
		add
		{
			Action<SingleEpEpoch> val = this.m_NewEpochReady;
			Action<SingleEpEpoch> val2;
			do
			{
				val2 = val;
				Action<SingleEpEpoch> val3 = (Action<SingleEpEpoch>)(object)Delegate.Combine((Delegate)(object)val2, (Delegate)(object)value);
				val = Interlocked.CompareExchange<Action<SingleEpEpoch>>(ref this.m_NewEpochReady, val3, val2);
			}
			while (val != val2);
		}
		[CompilerGenerated]
		remove
		{
			Action<SingleEpEpoch> val = this.m_NewEpochReady;
			Action<SingleEpEpoch> val2;
			do
			{
				val2 = val;
				Action<SingleEpEpoch> val3 = (Action<SingleEpEpoch>)(object)Delegate.Remove((Delegate)(object)val2, (Delegate)(object)value);
				val = Interlocked.CompareExchange<Action<SingleEpEpoch>>(ref this.m_NewEpochReady, val3, val2);
			}
			while (val != val2);
		}
	}

	public SingleEpEpoch(ulong startIndex, int length)
	{
		this.startIndex = startIndex;
		this.length = length;
	}

	public void AddEegData(EegData[] data)
	{
		//IL_000f: Unknown result type (might be due to invalid IL or missing references)
		//IL_0014: Unknown result type (might be due to invalid IL or missing references)
		//IL_0075: Unknown result type (might be due to invalid IL or missing references)
		//IL_007b: Unknown result type (might be due to invalid IL or missing references)
		//IL_0081: Unknown result type (might be due to invalid IL or missing references)
		//IL_0087: Unknown result type (might be due to invalid IL or missing references)
		//IL_008d: Unknown result type (might be due to invalid IL or missing references)
		//IL_0093: Unknown result type (might be due to invalid IL or missing references)
		//IL_009c: Unknown result type (might be due to invalid IL or missing references)
		//IL_00a2: Unknown result type (might be due to invalid IL or missing references)
		//IL_00a6: Unknown result type (might be due to invalid IL or missing references)
		//IL_00ac: Unknown result type (might be due to invalid IL or missing references)
		//IL_01de: Unknown result type (might be due to invalid IL or missing references)
		//IL_01e3: Unknown result type (might be due to invalid IL or missing references)
		//IL_01e7: Unknown result type (might be due to invalid IL or missing references)
		//IL_01ed: Unknown result type (might be due to invalid IL or missing references)
		//IL_01f3: Unknown result type (might be due to invalid IL or missing references)
		//IL_01f9: Unknown result type (might be due to invalid IL or missing references)
		//IL_01ff: Unknown result type (might be due to invalid IL or missing references)
		//IL_0205: Unknown result type (might be due to invalid IL or missing references)
		//IL_020e: Unknown result type (might be due to invalid IL or missing references)
		//IL_0214: Unknown result type (might be due to invalid IL or missing references)
		//IL_0216: Unknown result type (might be due to invalid IL or missing references)
		if (data == null || !Enumerable.Any<EegData>((IEnumerable<EegData>)(object)data))
		{
			return;
		}
		ulong valueOrDefault = data[0].Timestamp.GetValueOrDefault();
		int num = data[0].Data.Length;
		if (startIndex > (ulong)((long)valueOrDefault + (long)num) || (ulong)((long)startIndex + (long)length) < valueOrDefault)
		{
			return;
		}
		if (EpochData == null)
		{
			EpochData = new EegData[data.Length];
			for (int i = 0; i < EpochData.Length; i++)
			{
				EegData[] epochData = EpochData;
				int num2 = i;
				double[] data2 = Array.Empty<double>();
				epochData[num2] = new EegData(null, default(Nullable<ulong>), data2);
			}
		}
		int num3 = 0;
		int num4 = 0;
		if (startIndex >= valueOrDefault && startIndex < (ulong)((long)valueOrDefault + (long)num))
		{
			num3 = (int)(startIndex - valueOrDefault);
			num4 = Math.Min(num - num3, length);
		}
		else if (startIndex < valueOrDefault && (ulong)((long)startIndex + (long)length) >= valueOrDefault)
		{
			num4 = Math.Min(num, length - EpochData[0].Data.Length);
		}
		for (int j = 0; j < data.Length; j++)
		{
			EegData[] epochData2 = EpochData;
			int num5 = j;
			EegData previous = EpochData[j];
			double[] data2 = Enumerable.ToArray<double>(Enumerable.Concat<double>((IEnumerable<double>)(object)EpochData[j].Data, Enumerable.Take<double>(Enumerable.Skip<double>((IEnumerable<double>)(object)data[j].Data, num3), num4)));
			double[] dataDetectorFilter = Enumerable.ToArray<double>(Enumerable.Concat<double>((IEnumerable<double>)(object)EpochData[j].DataDetectorFilter, Enumerable.Take<double>(Enumerable.Skip<double>((IEnumerable<double>)(object)data[j].Data, num3), num4)));
			double[] dataRecordingFilter = Enumerable.ToArray<double>(Enumerable.Concat<double>((IEnumerable<double>)(object)EpochData[j].DataRecordingFilter, Enumerable.Take<double>(Enumerable.Skip<double>((IEnumerable<double>)(object)data[j].Data, num3), num4)));
			Nullable<PreAmplifierChannel> preAmplifierChannel = data[j].PreAmplifierChannel;
			epochData2[num5] = new EegData(previous, default(Nullable<ulong>), data2, default(Nullable<bool>), null, null, default(Nullable<int>), null, null, null, null, null, default(Nullable<double>), preAmplifierChannel, dataRecordingFilter, dataDetectorFilter);
		}
		if (EpochData[0].Data.Length == length)
		{
			this.NewEpochReady?.Invoke(this);
		}
	}
}
