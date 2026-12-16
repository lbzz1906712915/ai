using System;
using System.Collections.Generic;
using System.Linq;
using System.Runtime.CompilerServices;
using System.Threading;
using Demant.Interface.Hardware.Ep.MultiBand;
using Demant.PlatformInternal.EpCore.Analyzers.MultiBand;
using Demant.PlatformInternal.EpCore.Analyzers.PreAnalyzers;
using Demant.PlatformInternal.EpCore.Data;
using Demant.PlatformInternal.Interface.HardwareControl.Abr;

namespace Demant.PlatformInternal.EpCore.Analyzers;

public class AnalyzerManagerMultiBand : Object
{
	private readonly IRecordSplitterMultiBand recordSplitter;

	private readonly AnalyzerType[] analyzerTypes;

	private readonly IPreAnalyzer[] preAnalyzers;

	private readonly Dictionary<ISingleMultiBandTest, IAnalyzer[]> testAnalyzers = new Dictionary<ISingleMultiBandTest, IAnalyzer[]>();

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

	public AnalyzerManagerMultiBand(PreAnalyzerType[] preAnalyzerTypes, IRecordSplitterMultiBand recordSplitter, AnalyzerType[] analyzerTypes, PreAnalyzerSettings preAnalyzerSettings, IRawEeg rawEeg)
	{
		this.NewData = delegate
		{
		};
		((Object)this)._002Ector();
		this.recordSplitter = recordSplitter;
		this.analyzerTypes = analyzerTypes;
		preAnalyzers = PreAnalyzerFactory.CreatePreAnalyzers(preAnalyzerTypes, preAnalyzerSettings);
		recordSplitter.NewAnalyzerData += OnNewAnalyzerData;
		rawEeg.NewData += OnNewData;
	}

	public void AddTest(ISingleMultiBandTest test)
	{
		if (testAnalyzers.ContainsKey(test))
		{
			RemoveTest(test);
		}
		testAnalyzers.Add(test, AnalyzerFactory.CreateAnalyzers(analyzerTypes, null));
		recordSplitter.AddTest(test);
	}

	public void RemoveTest(ISingleMultiBandTest test)
	{
		testAnalyzers.Remove(test);
		recordSplitter.RemoveTest(test);
	}

	private void OnNewData(EegData[] data)
	{
		EegData[] data2 = Enumerable.ToArray<EegData>((IEnumerable<EegData>)(object)Enumerable.Aggregate<IPreAnalyzer, EegData[]>((IEnumerable<IPreAnalyzer>)(object)preAnalyzers, Enumerable.ToArray<EegData>(Enumerable.Select<EegData, EegData>((IEnumerable<EegData>)(object)data, (Func<EegData, EegData>)((EegData d) => new EegData(d)))), (Func<EegData[], IPreAnalyzer, EegData[]>)((EegData[] newData, IPreAnalyzer analyzers) => analyzers.ProcessOfSkip(newData))));
		recordSplitter.SplitIntoEpochs(data2);
	}

	private void OnNewAnalyzerData(ISingleMultiBandTest test, AnalyzerData newData)
	{
		//IL_0021: Unknown result type (might be due to invalid IL or missing references)
		//IL_0027: Unknown result type (might be due to invalid IL or missing references)
		if (testAnalyzers.ContainsKey(test))
		{
			AnalyzerData analyzerData = Enumerable.Aggregate<IAnalyzer, AnalyzerData>((IEnumerable<IAnalyzer>)(object)testAnalyzers[test], new AnalyzerData(newData), (Func<AnalyzerData, IAnalyzer, AnalyzerData>)((AnalyzerData data, IAnalyzer analyzer) => analyzer.ProcessOrSkip(data)));
			if (analyzerData != null)
			{
				this.NewData.Invoke(analyzerData);
			}
		}
	}
}
