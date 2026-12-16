using System;
using System.Collections.Generic;
using System.Linq;
using System.Runtime.CompilerServices;
using System.Threading;
using Demant.Interface.Hardware.Auxiliary.PreAmplifier.Definitions;
using Demant.Interface.Hardware.Ep.Data;
using Demant.Interface.Hardware.Ep.Definitions;
using Demant.PlatformInternal.EpCore.Analyzers.PreAnalyzers;
using Demant.PlatformInternal.EpCore.Analyzers.RecordHandlers;
using Demant.PlatformInternal.EpCore.Data;
using Demant.PlatformInternal.Interface.HardwareControl.Abr;

namespace Demant.PlatformInternal.EpCore.Analyzers;

public class AnalyzerManager : Object
{
	[CompilerGenerated]
	private sealed class _003C_003Ec__DisplayClass10_0 : Object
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

	private readonly IRecordHandler recordHandler;

	private readonly IAnalyzer[] analyzers;

	private readonly IPreAnalyzer[] preAnalyzers;

	private readonly IRawEeg rawEeg;

	[CompilerGenerated]
	private Action<AnalyzerData> m_NewData;

	[CompilerGenerated]
	private Action<RawEegData> m_NewRawData;

	public event Action<AnalyzerData> NewData
	{
		[CompilerGenerated]
		add
		{
			Action<AnalyzerData> val = this.m_NewData;
			Action<AnalyzerData> val2;
			do
			{
				val2 = val;
				Action<AnalyzerData> val3 = (Action<AnalyzerData>)(object)Delegate.Combine((Delegate)(object)val2, (Delegate)(object)value);
				val = Interlocked.CompareExchange<Action<AnalyzerData>>(ref this.m_NewData, val3, val2);
			}
			while (val != val2);
		}
		[CompilerGenerated]
		remove
		{
			Action<AnalyzerData> val = this.m_NewData;
			Action<AnalyzerData> val2;
			do
			{
				val2 = val;
				Action<AnalyzerData> val3 = (Action<AnalyzerData>)(object)Delegate.Remove((Delegate)(object)val2, (Delegate)(object)value);
				val = Interlocked.CompareExchange<Action<AnalyzerData>>(ref this.m_NewData, val3, val2);
			}
			while (val != val2);
		}
	}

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

	internal AnalyzerManager(PreAnalyzerType[] preAnalyzerAverageBranch, PreAnalyzerType[] preAnalyzerDetectorBranch, IRecordHandler recordHandler, AnalyzerType[] analyzerTypes, PreAnalyzerSettings preAnalyzerSettings, AnalyzerSettings analyzerSettings, IRawEeg rawEeg)
	{
		this.NewData = delegate
		{
		};
		this.NewRawData = delegate
		{
		};
		((Object)this)._002Ector();
		this.recordHandler = recordHandler;
		preAnalyzers = PreAnalyzerFactory.CreatePreAnalyzers(preAnalyzerAverageBranch, preAnalyzerSettings);
		PreAnalyzerSettings settings = new PreAnalyzerSettings(DetectorFrequencies.GetHighPassFilter(analyzerSettings.RegionOfInterest.Length, analyzerSettings.SampleRate), DetectorFrequencies.GetLowPassFilter(analyzerSettings.RegionOfInterest.Length, analyzerSettings.SampleRate), saveDataToFile: false, "", useForDetectorBranch: true);
		preAnalyzers = Enumerable.ToArray<IPreAnalyzer>(Enumerable.Concat<IPreAnalyzer>((IEnumerable<IPreAnalyzer>)(object)preAnalyzers, (IEnumerable<IPreAnalyzer>)(object)PreAnalyzerFactory.CreatePreAnalyzers(preAnalyzerDetectorBranch, settings)));
		analyzers = AnalyzerFactory.CreateAnalyzers(analyzerTypes, analyzerSettings);
		this.rawEeg = rawEeg;
		recordHandler.NewData += OnNewAnalyzerData;
		rawEeg.NewData += OnNewData;
	}

	public void Reset()
	{
		IAnalyzer[] array = analyzers;
		for (int i = 0; i < array.Length; i++)
		{
			array[i].Reset();
		}
		recordHandler.Reset();
	}

	private void OnNewData(EegData[] data)
	{
		EegData[] eegDatas = Enumerable.ToArray<EegData>((IEnumerable<EegData>)(object)Enumerable.Aggregate<IPreAnalyzer, EegData[]>((IEnumerable<IPreAnalyzer>)(object)preAnalyzers, Enumerable.ToArray<EegData>(Enumerable.Select<EegData, EegData>((IEnumerable<EegData>)(object)data, (Func<EegData, EegData>)((EegData d) => new EegData(d)))), (Func<EegData[], IPreAnalyzer, EegData[]>)((EegData[] newData, IPreAnalyzer firstAnalyzers) => firstAnalyzers.ProcessOfSkip(newData))));
		recordHandler.AddNewData(eegDatas);
		SendRawData(eegDatas);
	}

	private void OnNewAnalyzerData(EegData[] data)
	{
		//IL_0006: Unknown result type (might be due to invalid IL or missing references)
		//IL_000b: Unknown result type (might be due to invalid IL or missing references)
		//IL_0030: Unknown result type (might be due to invalid IL or missing references)
		Nullable<bool> rejected = Enumerable.First<EegData>((IEnumerable<EegData>)(object)data).Rejected;
		Nullable<RejectionReason> rejectionReason = default(Nullable<RejectionReason>);
		rejectionReason._002Ector((!rejected.HasValue || rejected.Value) ? RejectionReason.MaximumLevel : RejectionReason.Accepted);
		AnalyzerData analyzerData = Enumerable.Aggregate<IAnalyzer, AnalyzerData>((IEnumerable<IAnalyzer>)(object)analyzers, new AnalyzerData(data, rejectionReason), (Func<AnalyzerData, IAnalyzer, AnalyzerData>)((AnalyzerData d, IAnalyzer analyzer) => analyzer.ProcessOrSkip(d)));
		if (analyzerData != null)
		{
			this.NewData.Invoke(analyzerData);
		}
	}

	private void SendRawData(EegData[] eegDatas)
	{
		this.NewRawData.Invoke(new RawEegData(GetRawEegDataSingle(eegDatas, PreAmplifierChannel.ChannelLeft), GetRawEegDataSingle(eegDatas, PreAmplifierChannel.ChannelRight), GetRawEegDataSingle(eegDatas, PreAmplifierChannel.Channel3), GetRawEegDataSingle(eegDatas, PreAmplifierChannel.Channel4), 2.0833333333333333E-05));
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

	private RawEegDataSingle GetRawEegDataSingle(EegData[] eegDatas, PreAmplifierChannel channel)
	{
		//IL_0049: Unknown result type (might be due to invalid IL or missing references)
		_003C_003Ec__DisplayClass10_0 CS_0024_003C_003E8__locals0 = new _003C_003Ec__DisplayClass10_0();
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
}
