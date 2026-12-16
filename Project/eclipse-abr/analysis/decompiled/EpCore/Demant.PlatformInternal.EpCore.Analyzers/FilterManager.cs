using System;
using System.Collections.Generic;
using System.Linq;
using System.Runtime.CompilerServices;
using System.Threading;
using Demant.Interface.Hardware.Auxiliary.PreAmplifier.Definitions;
using Demant.Interface.Hardware.Ep.Data;
using Demant.Interface.Hardware.Ep.Definitions;
using Demant.PlatformInternal.EpCore.Analyzers.PreAnalyzers;
using Demant.PlatformInternal.Interface.HardwareControl.Abr;

namespace Demant.PlatformInternal.EpCore.Analyzers;

public class FilterManager : Object
{
	[CompilerGenerated]
	private sealed class _003C_003Ec__DisplayClass6_0 : Object
	{
		public PreAmplifierChannel channel;

		internal bool _003CGetRawEegDataSingle_003Eb__0(EegData e)
		{
			//IL_0001: Unknown result type (might be due to invalid IL or missing references)
			//IL_0006: Unknown result type (might be due to invalid IL or missing references)
			Nullable<PreAmplifierChannel> preAmplifierChannel = e.PreAmplifierChannel;
			PreAmplifierChannel preAmplifierChannel2 = channel;
			return (preAmplifierChannel.GetValueOrDefault() == preAmplifierChannel2) & preAmplifierChannel.HasValue;
		}
	}

	private readonly IPreAnalyzer[] preAnalyzers;

	private const int SampleRate = 48000;

	[CompilerGenerated]
	private Action<RawEegData> m_NewRawData;

	[CompilerGenerated]
	private Action<EegData[]> m_FilteredData;

	public event Action<RawEegData> NewRawData
	{
		[CompilerGenerated]
		add
		{
			Action<RawEegData> val = this.m_NewRawData;
			Action<RawEegData> val2;
			do
			{
				val2 = val;
				Action<RawEegData> val3 = (Action<RawEegData>)(object)Delegate.Combine((Delegate)(object)val2, (Delegate)(object)value);
				val = Interlocked.CompareExchange<Action<RawEegData>>(ref this.m_NewRawData, val3, val2);
			}
			while (val != val2);
		}
		[CompilerGenerated]
		remove
		{
			Action<RawEegData> val = this.m_NewRawData;
			Action<RawEegData> val2;
			do
			{
				val2 = val;
				Action<RawEegData> val3 = (Action<RawEegData>)(object)Delegate.Remove((Delegate)(object)val2, (Delegate)(object)value);
				val = Interlocked.CompareExchange<Action<RawEegData>>(ref this.m_NewRawData, val3, val2);
			}
			while (val != val2);
		}
	}

	public event Action<EegData[]> FilteredData
	{
		[CompilerGenerated]
		add
		{
			Action<EegData[]> val = this.m_FilteredData;
			Action<EegData[]> val2;
			do
			{
				val2 = val;
				Action<EegData[]> val3 = (Action<EegData[]>)(object)Delegate.Combine((Delegate)(object)val2, (Delegate)(object)value);
				val = Interlocked.CompareExchange<Action<EegData[]>>(ref this.m_FilteredData, val3, val2);
			}
			while (val != val2);
		}
		[CompilerGenerated]
		remove
		{
			Action<EegData[]> val = this.m_FilteredData;
			Action<EegData[]> val2;
			do
			{
				val2 = val;
				Action<EegData[]> val3 = (Action<EegData[]>)(object)Delegate.Remove((Delegate)(object)val2, (Delegate)(object)value);
				val = Interlocked.CompareExchange<Action<EegData[]>>(ref this.m_FilteredData, val3, val2);
			}
			while (val != val2);
		}
	}

	internal FilterManager(PreAnalyzerType[] preAnalyzerAverageBranch, PreAnalyzerType[] preAnalyzerDetectorBranch, PreAnalyzerSettings preAnalyzerSettings, AnalyzerSettings analyzerSettings, IRawEeg rawEeg)
	{
		this.NewRawData = delegate
		{
		};
		this.FilteredData = delegate
		{
		};
		((Object)this)._002Ector();
		preAnalyzers = PreAnalyzerFactory.CreatePreAnalyzers(preAnalyzerAverageBranch, preAnalyzerSettings);
		PreAnalyzerSettings settings = new PreAnalyzerSettings(DetectorFrequencies.GetHighPassFilter(analyzerSettings.RegionOfInterest.Length, analyzerSettings.SampleRate), DetectorFrequencies.GetLowPassFilter(analyzerSettings.RegionOfInterest.Length, analyzerSettings.SampleRate), saveDataToFile: false, "", useForDetectorBranch: true);
		preAnalyzers = Enumerable.ToArray<IPreAnalyzer>(Enumerable.Concat<IPreAnalyzer>((IEnumerable<IPreAnalyzer>)(object)preAnalyzers, (IEnumerable<IPreAnalyzer>)(object)PreAnalyzerFactory.CreatePreAnalyzers(preAnalyzerDetectorBranch, settings)));
		rawEeg.NewData += OnNewData;
	}

	public void Reset()
	{
		IPreAnalyzer[] array = preAnalyzers;
		for (int i = 0; i < array.Length; i++)
		{
			array[i].Reset();
		}
	}

	private void OnNewData(EegData[] data)
	{
		EegData[] array = Enumerable.ToArray<EegData>((IEnumerable<EegData>)(object)Enumerable.Aggregate<IPreAnalyzer, EegData[]>((IEnumerable<IPreAnalyzer>)(object)preAnalyzers, Enumerable.ToArray<EegData>(Enumerable.Select<EegData, EegData>((IEnumerable<EegData>)(object)data, (Func<EegData, EegData>)((EegData d) => new EegData(d)))), (Func<EegData[], IPreAnalyzer, EegData[]>)((EegData[] newData, IPreAnalyzer firstAnalyzers) => firstAnalyzers.ProcessOfSkip(newData))));
		SendRawData(array);
		this.FilteredData?.Invoke(array);
	}

	private void SendRawData(EegData[] eegDatas)
	{
		this.NewRawData?.Invoke(new RawEegData(GetRawEegDataSingle(eegDatas, PreAmplifierChannel.ChannelLeft), GetRawEegDataSingle(eegDatas, PreAmplifierChannel.ChannelRight), GetRawEegDataSingle(eegDatas, PreAmplifierChannel.Channel3), GetRawEegDataSingle(eegDatas, PreAmplifierChannel.Channel4), 2.0833333333333333E-05));
	}

	private RawEegDataSingle GetRawEegDataSingle(EegData[] eegDatas, PreAmplifierChannel channel)
	{
		//IL_0049: Unknown result type (might be due to invalid IL or missing references)
		_003C_003Ec__DisplayClass6_0 CS_0024_003C_003E8__locals0 = new _003C_003Ec__DisplayClass6_0();
		CS_0024_003C_003E8__locals0.channel = channel;
		EegData[] array = Enumerable.ToArray<EegData>(Enumerable.Where<EegData>((IEnumerable<EegData>)(object)eegDatas, (Func<EegData, bool>)delegate(EegData e)
		{
			//IL_0001: Unknown result type (might be due to invalid IL or missing references)
			//IL_0006: Unknown result type (might be due to invalid IL or missing references)
			Nullable<PreAmplifierChannel> preAmplifierChannel = e.PreAmplifierChannel;
			PreAmplifierChannel channel2 = CS_0024_003C_003E8__locals0.channel;
			return (preAmplifierChannel.GetValueOrDefault() == channel2) & preAmplifierChannel.HasValue;
		}));
		if (!Enumerable.Any<EegData>((IEnumerable<EegData>)(object)array))
		{
			return null;
		}
		EegData eegData = Enumerable.First<EegData>((IEnumerable<EegData>)(object)array);
		return new RawEegDataSingle(eegData.DataRecordingFilter, GetRejectionReason(eegData), CS_0024_003C_003E8__locals0.channel, eegData.Timestamp);
	}

	private static RejectionReason GetRejectionReason(EegData eegData)
	{
		//IL_0001: Unknown result type (might be due to invalid IL or missing references)
		//IL_0006: Unknown result type (might be due to invalid IL or missing references)
		//IL_0011: Unknown result type (might be due to invalid IL or missing references)
		//IL_0016: Unknown result type (might be due to invalid IL or missing references)
		if (!eegData.Rejected.HasValue || !eegData.Rejected.Value)
		{
			return RejectionReason.Accepted;
		}
		return RejectionReason.MaximumLevel;
	}
}
