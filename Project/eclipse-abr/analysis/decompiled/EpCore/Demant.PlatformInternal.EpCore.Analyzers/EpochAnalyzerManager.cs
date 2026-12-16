using System;
using System.Collections.Generic;
using System.Linq;
using System.Runtime.CompilerServices;
using System.Threading;
using Demant.Interface.Hardware.Ep.Definitions;
using Demant.PlatformInternal.EpCore.Analyzers.RecordHandlers;
using Demant.PlatformInternal.EpCore.Data;
using Demant.PlatformInternal.Interface.HardwareControl.Abr;

namespace Demant.PlatformInternal.EpCore.Analyzers;

public class EpochAnalyzerManager : Object
{
	private readonly IRecordHandler recordHandler;

	private readonly IAnalyzer[] analyzers;

	[CompilerGenerated]
	private Action<AnalyzerData> m_NewData;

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

	internal EpochAnalyzerManager(IRecordHandler recordHandler, AnalyzerType[] analyzerTypes, AnalyzerSettings analyzerSettings)
	{
		this.NewData = delegate
		{
		};
		((Object)this)._002Ector();
		this.recordHandler = recordHandler;
		analyzers = AnalyzerFactory.CreateAnalyzers(analyzerTypes, analyzerSettings);
		recordHandler.NewData += OnNewAnalyzerData;
	}

	public void AddData(EegData[] eegDatas)
	{
		recordHandler.AddNewData(eegDatas);
	}

	private void OnNewAnalyzerData(EegData[] data)
	{
		//IL_0011: Unknown result type (might be due to invalid IL or missing references)
		RejectionReason rejectionReason = data[0].RejectionReason;
		AnalyzerData analyzerData = Enumerable.Aggregate<IAnalyzer, AnalyzerData>((IEnumerable<IAnalyzer>)(object)analyzers, new AnalyzerData(data, new Nullable<RejectionReason>(rejectionReason)), (Func<AnalyzerData, IAnalyzer, AnalyzerData>)((AnalyzerData d, IAnalyzer analyzer) => analyzer.ProcessOrSkip(d)));
		if (analyzerData != null)
		{
			this.NewData.Invoke(analyzerData);
		}
	}
}
