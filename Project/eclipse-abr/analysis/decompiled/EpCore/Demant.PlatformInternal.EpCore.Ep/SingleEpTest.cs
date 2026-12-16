using System;
using System.Collections.Generic;
using System.Linq;
using System.Runtime.CompilerServices;
using System.Threading;
using Demant.CommonTools.Collections;
using Demant.Interface.Hardware.Auxiliary.PreAmplifier.Definitions;
using Demant.Interface.Hardware.Ep;
using Demant.Interface.Hardware.Ep.Data;
using Demant.Interface.Hardware.Ep.Definitions;
using Demant.Interface.Hardware.Ep.Settings;
using Demant.Interface.Hardware.Exceptions;
using Demant.PlatformInternal.EpCore.Analyzers;
using Demant.PlatformInternal.EpCore.Analyzers.RecordHandlers;
using Demant.PlatformInternal.EpCore.Data;
using Demant.PlatformInternal.Interface.HardwareControl.Abr;

namespace Demant.PlatformInternal.EpCore.Ep;

internal class SingleEpTest : Object, ISingleEpTest
{
	[CompilerGenerated]
	private sealed class _003C_003Ec__DisplayClass10_0 : Object
	{
		public AnalyzerData analyzerData;

		public QualityMeasure[] qualityMeasure;

		internal ResponseDataSingleChannel _003CNewAnalyzerData_003Eb__0(AverageData a, int i)
		{
			//IL_0013: Unknown result type (might be due to invalid IL or missing references)
			//IL_0018: Unknown result type (might be due to invalid IL or missing references)
			return ResponseDataSingleChannel.CreateInstance(a, analyzerData.ABuffer.EegDatas[i].PreAmplifierChannel.GetValueOrDefault(), qualityMeasure[i]);
		}
	}

	[CompilerGenerated]
	private sealed class _003C_003Ec__DisplayClass7_0 : Object
	{
		public int length;

		internal ResponseDataSingleChannel _003CStart_003Eb__0(PreAmplifierChannel c)
		{
			return ResponseDataSingleChannel.CreateInstance(new AverageData(Enumerable.ToArray<double>(Enumerable.Repeat<double>(0.0, length)), Enumerable.ToArray<double>(Enumerable.Repeat<double>(0.0, length)), Enumerable.ToArray<double>(Enumerable.Repeat<double>(0.0, length))), c, QualityMeasure.Default);
		}
	}

	private readonly IRecordHandler recordHandler;

	private readonly EpochAnalyzerManager analyzerManager;

	private bool isRunning;

	private bool isStopped;

	private ResponseData lastResponseData = ResponseData.Default();

	private const int SampleRate = 48000;

	[CompilerGenerated]
	private Action<ResponseData> m_Started;

	[CompilerGenerated]
	private Action<ResponseData> m_NewData;

	[CompilerGenerated]
	private Action<ResponseData, StoppingReason> m_Ended;

	[CompilerGenerated]
	private Action m_Paused;

	[field: CompilerGenerated]
	public EpSettings Settings
	{
		[CompilerGenerated]
		get;
	}

	public event Action<ResponseData> Started
	{
		[CompilerGenerated]
		add
		{
			Action<ResponseData> val = this.m_Started;
			Action<ResponseData> val2;
			do
			{
				val2 = val;
				Action<ResponseData> val3 = (Action<ResponseData>)(object)Delegate.Combine((Delegate)(object)val2, (Delegate)(object)value);
				val = Interlocked.CompareExchange<Action<ResponseData>>(ref this.m_Started, val3, val2);
			}
			while (val != val2);
		}
		[CompilerGenerated]
		remove
		{
			Action<ResponseData> val = this.m_Started;
			Action<ResponseData> val2;
			do
			{
				val2 = val;
				Action<ResponseData> val3 = (Action<ResponseData>)(object)Delegate.Remove((Delegate)(object)val2, (Delegate)(object)value);
				val = Interlocked.CompareExchange<Action<ResponseData>>(ref this.m_Started, val3, val2);
			}
			while (val != val2);
		}
	}

	public event Action<ResponseData> NewData
	{
		[CompilerGenerated]
		add
		{
			Action<ResponseData> val = this.m_NewData;
			Action<ResponseData> val2;
			do
			{
				val2 = val;
				Action<ResponseData> val3 = (Action<ResponseData>)(object)Delegate.Combine((Delegate)(object)val2, (Delegate)(object)value);
				val = Interlocked.CompareExchange<Action<ResponseData>>(ref this.m_NewData, val3, val2);
			}
			while (val != val2);
		}
		[CompilerGenerated]
		remove
		{
			Action<ResponseData> val = this.m_NewData;
			Action<ResponseData> val2;
			do
			{
				val2 = val;
				Action<ResponseData> val3 = (Action<ResponseData>)(object)Delegate.Remove((Delegate)(object)val2, (Delegate)(object)value);
				val = Interlocked.CompareExchange<Action<ResponseData>>(ref this.m_NewData, val3, val2);
			}
			while (val != val2);
		}
	}

	public event Action<ResponseData, StoppingReason> Ended
	{
		[CompilerGenerated]
		add
		{
			Action<ResponseData, StoppingReason> val = this.m_Ended;
			Action<ResponseData, StoppingReason> val2;
			do
			{
				val2 = val;
				Action<ResponseData, StoppingReason> val3 = (Action<ResponseData, StoppingReason>)(object)Delegate.Combine((Delegate)(object)val2, (Delegate)(object)value);
				val = Interlocked.CompareExchange<Action<ResponseData, StoppingReason>>(ref this.m_Ended, val3, val2);
			}
			while (val != val2);
		}
		[CompilerGenerated]
		remove
		{
			Action<ResponseData, StoppingReason> val = this.m_Ended;
			Action<ResponseData, StoppingReason> val2;
			do
			{
				val2 = val;
				Action<ResponseData, StoppingReason> val3 = (Action<ResponseData, StoppingReason>)(object)Delegate.Remove((Delegate)(object)val2, (Delegate)(object)value);
				val = Interlocked.CompareExchange<Action<ResponseData, StoppingReason>>(ref this.m_Ended, val3, val2);
			}
			while (val != val2);
		}
	}

	public event Action Paused
	{
		[CompilerGenerated]
		add
		{
			//IL_0010: Unknown result type (might be due to invalid IL or missing references)
			//IL_0016: Expected O, but got Unknown
			Action val = this.m_Paused;
			Action val2;
			do
			{
				val2 = val;
				Action val3 = (Action)Delegate.Combine((Delegate)(object)val2, (Delegate)(object)value);
				val = Interlocked.CompareExchange<Action>(ref this.m_Paused, val3, val2);
			}
			while (val != val2);
		}
		[CompilerGenerated]
		remove
		{
			//IL_0010: Unknown result type (might be due to invalid IL or missing references)
			//IL_0016: Expected O, but got Unknown
			Action val = this.m_Paused;
			Action val2;
			do
			{
				val2 = val;
				Action val3 = (Action)Delegate.Remove((Delegate)(object)val2, (Delegate)(object)value);
				val = Interlocked.CompareExchange<Action>(ref this.m_Paused, val3, val2);
			}
			while (val != val2);
		}
	}

	public SingleEpTest(EpSettings settings, IRecordHandler recordHandler, int sampleLength)
	{
		//IL_0041: Unknown result type (might be due to invalid IL or missing references)
		//IL_0046: Unknown result type (might be due to invalid IL or missing references)
		//IL_005d: Unknown result type (might be due to invalid IL or missing references)
		//IL_0062: Unknown result type (might be due to invalid IL or missing references)
		Settings = settings;
		this.recordHandler = recordHandler;
		AnalyzerType[] array = new AnalyzerType[5];
		RuntimeHelpers.InitializeArray((Array)(object)array, (RuntimeFieldHandle)/*OpCode not supported: LdMemberToken*/);
		AnalyzerType[] analyzerTypes = array;
		AnalyzerSettings analyzerSettings = new AnalyzerSettings(sampleLength, settings.StopCriteria.MaximumSweeps / 2, 2, settings.AverageMethod.Value, new RegionOfInterest(0, sampleLength - 1), 48000, settings.TestPassCriteria.Value);
		analyzerManager = new EpochAnalyzerManager(recordHandler, analyzerTypes, analyzerSettings);
		analyzerManager.NewData += NewAnalyzerData;
	}

	public void Start()
	{
		//IL_0049: Unknown result type (might be due to invalid IL or missing references)
		//IL_004e: Unknown result type (might be due to invalid IL or missing references)
		_003C_003Ec__DisplayClass7_0 CS_0024_003C_003E8__locals0 = new _003C_003Ec__DisplayClass7_0();
		recordHandler.Reset();
		isRunning = true;
		CS_0024_003C_003E8__locals0.length = (int)Math.Round(48000.0 / Settings.Signal.StimulusRate);
		ResponseDataSingleChannel[] responseDataSingleChannels = Enumerable.ToArray<ResponseDataSingleChannel>(Enumerable.Select<PreAmplifierChannel, ResponseDataSingleChannel>((IEnumerable<PreAmplifierChannel>)(object)Settings.PreAmplifierSettings.AmplifierChannels.Value.ToArray<PreAmplifierChannel>(), (Func<PreAmplifierChannel, ResponseDataSingleChannel>)((PreAmplifierChannel c) => ResponseDataSingleChannel.CreateInstance(new AverageData(Enumerable.ToArray<double>(Enumerable.Repeat<double>(0.0, CS_0024_003C_003E8__locals0.length)), Enumerable.ToArray<double>(Enumerable.Repeat<double>(0.0, CS_0024_003C_003E8__locals0.length)), Enumerable.ToArray<double>(Enumerable.Repeat<double>(0.0, CS_0024_003C_003E8__locals0.length))), c, QualityMeasure.Default))));
		lastResponseData = new ResponseData(responseDataSingleChannels, RejectionReason.Accepted, 0, 0, 0, 2.0833333333333333E-05);
		this.Started?.Invoke(lastResponseData);
	}

	public void Stop()
	{
		Stop(StoppingReason.UserStopped);
	}

	public void AddFilteredData(EegData[] eegDatas)
	{
		if (isRunning)
		{
			analyzerManager.AddData(eegDatas);
		}
	}

	private void NewAnalyzerData(AnalyzerData analyzerData)
	{
		//IL_005d: Unknown result type (might be due to invalid IL or missing references)
		//IL_0062: Unknown result type (might be due to invalid IL or missing references)
		_003C_003Ec__DisplayClass10_0 CS_0024_003C_003E8__locals0 = new _003C_003Ec__DisplayClass10_0();
		CS_0024_003C_003E8__locals0.analyzerData = analyzerData;
		_ = CS_0024_003C_003E8__locals0.analyzerData.AverageDatas;
		SweepCounts sweepCounts = CS_0024_003C_003E8__locals0.analyzerData.SweepCounts;
		CS_0024_003C_003E8__locals0.qualityMeasure = CS_0024_003C_003E8__locals0.analyzerData.QualityMeasures;
		ResponseData responseData = (lastResponseData = new ResponseData(Enumerable.ToArray<ResponseDataSingleChannel>(Enumerable.Select<AverageData, ResponseDataSingleChannel>((IEnumerable<AverageData>)(object)CS_0024_003C_003E8__locals0.analyzerData.AverageDatas, (Func<AverageData, int, ResponseDataSingleChannel>)((AverageData a, int i) => ResponseDataSingleChannel.CreateInstance(a, CS_0024_003C_003E8__locals0.analyzerData.ABuffer.EegDatas[i].PreAmplifierChannel.GetValueOrDefault(), CS_0024_003C_003E8__locals0.qualityMeasure[i])))), CS_0024_003C_003E8__locals0.analyzerData.RejectionReason.GetValueOrDefault(RejectionReason.MaximumLevel), sweepCounts.Accepted, sweepCounts.Rejected, sweepCounts.Total, 2.0833333333333333E-05));
		this.NewData?.Invoke(responseData);
		if (responseData.AcceptedSweeps >= Settings.StopCriteria.MaximumSweeps)
		{
			Stop(StoppingReason.MaxAcceptedSweepsStopped);
		}
	}

	public void UpdateMaximumSweepCount(int maximumSampleCount)
	{
		if (isStopped)
		{
			throw new MeasurementRunningException("The measurment has allready reach it's maximun sweep count");
		}
	}

	private void Stop(StoppingReason reason)
	{
		isRunning = false;
		isStopped = true;
		this.Ended?.Invoke(lastResponseData, reason);
	}
}
