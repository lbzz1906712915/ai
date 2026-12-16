using System;
using System.Runtime.CompilerServices;
using System.Threading;
using Demant.Interface.Hardware.Ep.Definitions;
using Demant.PlatformInternal.EpCore.Analyzers;
using Demant.PlatformInternal.EpCore.Analyzers.PreAnalyzers;
using Demant.PlatformInternal.EpCore.Analyzers.RecordHandlers;
using Demant.PlatformInternal.EpCore.Data;

namespace Demant.PlatformInternal.EpCore.Factories;

public class FmpiAnalyzer : Object, IFmpiAnalyzer
{
	private readonly AnalyzerManager analyzerManager;

	private readonly FmpiRawEeg rawEeg;

	[CompilerGenerated]
	private Action<Response> m_NewData;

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

	public FmpiAnalyzer(FmpiAnalyzerSettings settings)
	{
		PreAnalyzerType[] preAnalyzerAverageBranch = Array.Empty<PreAnalyzerType>();
		PreAnalyzerType[] preAnalyzerDetectorBranch = new PreAnalyzerType[2]
		{
			PreAnalyzerType.LowPassSingleShotFilter,
			PreAnalyzerType.HighPassSingleShotFilter
		};
		AnalyzerType[] array = new AnalyzerType[4];
		RuntimeHelpers.InitializeArray((Array)(object)array, (RuntimeFieldHandle)/*OpCode not supported: LdMemberToken*/);
		AnalyzerType[] analyzerTypes = array;
		PreAnalyzerSettings preAnalyzerSettings = new PreAnalyzerSettings();
		AnalyzerSettings analyzerSettings = new AnalyzerSettings(settings.DataLength, settings.NumberOfBlocks, 2, AverageType.Fmpi, settings.RegionOfInterest, settings.SampleRate, settings.PassCriteria);
		IRecordHandler recordHandler = RecordHandlerFactory.CreateRecordHandler(RecordHandlerType.SimpleRecordHandler);
		rawEeg = new FmpiRawEeg();
		analyzerManager = new AnalyzerManager(preAnalyzerAverageBranch, preAnalyzerDetectorBranch, recordHandler, analyzerTypes, preAnalyzerSettings, analyzerSettings, rawEeg);
		analyzerManager.NewData += NewAnalyzerData;
	}

	private void NewAnalyzerData(AnalyzerData data)
	{
		Response response = new Response(data.SweepCounts, data.AverageDatas[0], data.AverageDatas[1], data.QualityMeasures[0]);
		this.NewData?.Invoke(response);
	}

	public void AddEpoch(double[] epoch)
	{
	}

	public void AddEpoch(double[] ipsiA, double[] ipsiB, double[] contraA, double[] contraB)
	{
		rawEeg.AddEpoch(ipsiA, contraA);
		rawEeg.AddEpoch(ipsiB, contraB);
	}
}
