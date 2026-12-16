using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.Linq;
using System.Runtime.CompilerServices;
using System.Threading;
using Demant.CommonTools.Collections;
using Demant.Interface.Hardware;
using Demant.Interface.Hardware.Auxiliary.PreAmplifier;
using Demant.Interface.Hardware.Auxiliary.PreAmplifier.Definitions;
using Demant.Interface.Hardware.Ep;
using Demant.Interface.Hardware.Ep.Data;
using Demant.Interface.Hardware.Ep.Definitions;
using Demant.Interface.Hardware.Ep.Settings;
using Demant.Interface.Hardware.Exceptions;
using Demant.PlatformInternal.EpCore.Analyzers;
using Demant.PlatformInternal.EpCore.Analyzers.PreAnalyzers;
using Demant.PlatformInternal.EpCore.Analyzers.RecordHandlers;
using Demant.PlatformInternal.Interface.HardwareControl.Abr;
using Demant.PlatformInternal.Interface.HardwareControl.Hardware;
using Demant.PlatformInternal.Tools;
using Demant.PlatformInternal.Tools.States;
using Ia.MessageBus;
using MathNet.Numerics.Statistics;

namespace Demant.PlatformInternal.EpCore.Ep;

internal class EpMeasurement : MeasurementBase, IEpMeasurement, IMeasurement
{
	private const int SampleRate = 48000;

	private readonly IRawEeg rawEeg;

	private readonly AbrUserControl abrUserControl;

	private FilterManager filterManager;

	private readonly ISignalSetter signalSetter;

	private readonly Broker broker;

	private readonly IBatteryControl batteryControl;

	private EpSettings settings = EpSettings.Default;

	private IElectrodeImpedanceTest electrodeImpedanceTest;

	private double[] rmsNoise;

	private int eegCounter;

	[CompilerGenerated]
	private Action<RawEegData> m_RawData;

	[CompilerGenerated]
	private Action<ResponseData> m_DataMeasured;

	public EpSettings StartSettings
	{
		get
		{
			return settings;
		}
		set
		{
			if (settings != value)
			{
				settings = value;
				if (TestState == TestState.Idle && base.IsRunning)
				{
					signalSetter.SetStimulusSignal(settings.Signal, settings.MaskingSignal);
					CreateFilterManager();
				}
			}
		}
	}

	[field: CompilerGenerated]
	public TestState TestState
	{
		[CompilerGenerated]
		get;
		[CompilerGenerated]
		private set;
	}

	[field: CompilerGenerated]
	public ISingleEpTest CurrentTest
	{
		[CompilerGenerated]
		get;
		[CompilerGenerated]
		private set;
	}

	public event Action<RawEegData> RawData
	{
		[CompilerGenerated]
		add
		{
			Action<RawEegData> val = this.m_RawData;
			Action<RawEegData> val2;
			do
			{
				val2 = val;
				Action<RawEegData> val3 = (Action<RawEegData>)(object)Delegate.Combine((Delegate)(object)val2, (Delegate)(object)value);
				val = Interlocked.CompareExchange<Action<RawEegData>>(ref this.m_RawData, val3, val2);
			}
			while (val != val2);
		}
		[CompilerGenerated]
		remove
		{
			Action<RawEegData> val = this.m_RawData;
			Action<RawEegData> val2;
			do
			{
				val2 = val;
				Action<RawEegData> val3 = (Action<RawEegData>)(object)Delegate.Remove((Delegate)(object)val2, (Delegate)(object)value);
				val = Interlocked.CompareExchange<Action<RawEegData>>(ref this.m_RawData, val3, val2);
			}
			while (val != val2);
		}
	}

	public event Action<ResponseData> DataMeasured
	{
		[CompilerGenerated]
		add
		{
			Action<ResponseData> val = this.m_DataMeasured;
			Action<ResponseData> val2;
			do
			{
				val2 = val;
				Action<ResponseData> val3 = (Action<ResponseData>)(object)Delegate.Combine((Delegate)(object)val2, (Delegate)(object)value);
				val = Interlocked.CompareExchange<Action<ResponseData>>(ref this.m_DataMeasured, val3, val2);
			}
			while (val != val2);
		}
		[CompilerGenerated]
		remove
		{
			Action<ResponseData> val = this.m_DataMeasured;
			Action<ResponseData> val2;
			do
			{
				val2 = val;
				Action<ResponseData> val3 = (Action<ResponseData>)(object)Delegate.Remove((Delegate)(object)val2, (Delegate)(object)value);
				val = Interlocked.CompareExchange<Action<ResponseData>>(ref this.m_DataMeasured, val3, val2);
			}
			while (val != val2);
		}
	}

	public EpMeasurement(MeasurementLogic measurementLogic, RunningState runningState, IRawEeg rawEeg, AbrUserControl abrUserControl, ISignalSetter signalSetter, IElectrodeImpedanceTest electrodeImpedanceTest, Broker broker, IBatteryControl batteryControl)
	{
		this.DataMeasured = delegate
		{
		};
		base._002Ector(measurementLogic, runningState);
		this.rawEeg = rawEeg;
		this.abrUserControl = abrUserControl;
		this.signalSetter = signalSetter;
		this.electrodeImpedanceTest = electrodeImpedanceTest;
		this.broker = broker;
		this.batteryControl = batteryControl;
		TestState = TestState.NotStarted;
	}

	public override void Start()
	{
		//IL_0024: Unknown result type (might be due to invalid IL or missing references)
		//IL_0029: Unknown result type (might be due to invalid IL or missing references)
		//IL_0037: Unknown result type (might be due to invalid IL or missing references)
		//IL_003c: Unknown result type (might be due to invalid IL or missing references)
		//IL_00de: Unknown result type (might be due to invalid IL or missing references)
		//IL_011b: Unknown result type (might be due to invalid IL or missing references)
		CreateFilterManager();
		rmsNoise = (double[])(object)new Double[4];
		base.Start();
		abrUserControl.Settings = new AbrUserControlSettings(StartSettings.EarSide.Value, StartSettings.Output.Value, StartSettings.Signal, StartSettings.MaskingOutput, StartSettings.PreAmplifierSettings);
		PreAmplifierGain[] preAmplifierGains = Enumerable.ToArray<PreAmplifierGain>(Enumerable.Select<SingleChannelPreAmplifierSettings, PreAmplifierGain>(Enumerable.Where<SingleChannelPreAmplifierSettings>((IEnumerable<SingleChannelPreAmplifierSettings>)(object)StartSettings.PreAmplifierSettings.SingleChannelPreAmplifierSettings, (Func<SingleChannelPreAmplifierSettings, bool>)((SingleChannelPreAmplifierSettings s) => s.Channel != PreAmplifierChannel.None)), (Func<SingleChannelPreAmplifierSettings, PreAmplifierGain>)((SingleChannelPreAmplifierSettings s) => s.Gain)));
		rawEeg.Start(StartSettings.PreAmplifierSettings.AmplifierChannels, preAmplifierGains);
		signalSetter.Setup(StartSettings.Signal, StartSettings.MaskingSignal, StartSettings.RejectionSettings, StartSettings.PreAmplifierSettings.AmplifierChannels);
		abrUserControl.Start(this);
		TestState = TestState.Idle;
	}

	private void CreateFilterManager()
	{
		//IL_0079: Unknown result type (might be due to invalid IL or missing references)
		//IL_007e: Unknown result type (might be due to invalid IL or missing references)
		//IL_009b: Unknown result type (might be due to invalid IL or missing references)
		//IL_00a0: Unknown result type (might be due to invalid IL or missing references)
		int num = (int)(48000.0 / StartSettings.Signal.StimulusRate);
		PreAnalyzerType[] preAnalyzerAverageBranch = new PreAnalyzerType[2]
		{
			PreAnalyzerType.LowPassFilter,
			PreAnalyzerType.HighPassFilter
		};
		PreAnalyzerType[] preAnalyzerDetectorBranch = new PreAnalyzerType[2]
		{
			PreAnalyzerType.LowPassFilter,
			PreAnalyzerType.HighPassFilter
		};
		PreAnalyzerSettings preAnalyzerSettings = new PreAnalyzerSettings(StartSettings.FilterSettings.HighPassFilter, StartSettings.FilterSettings.LowPassFilter);
		AnalyzerSettings analyzerSettings = new AnalyzerSettings(num, StartSettings.StopCriteria.MaximumSweeps / 2, 2, StartSettings.AverageMethod.Value, new RegionOfInterest(0, num - 1), 48000, StartSettings.TestPassCriteria.Value);
		if (filterManager != null)
		{
			filterManager.NewRawData -= FilterManager_NewRawData;
			filterManager.FilteredData -= FilterManager_FilteredData;
		}
		filterManager = new FilterManager(preAnalyzerAverageBranch, preAnalyzerDetectorBranch, preAnalyzerSettings, analyzerSettings, rawEeg);
		filterManager.NewRawData += FilterManager_NewRawData;
		filterManager.FilteredData += FilterManager_FilteredData;
	}

	private void FilterManager_FilteredData(EegData[] eegDatas)
	{
		if (TestState == TestState.Testing && CurrentTest != null)
		{
			((SingleEpTest)CurrentTest).AddFilteredData(eegDatas);
		}
	}

	public override void Stop()
	{
		signalSetter.Reset();
		base.Stop();
		abrUserControl.Stop(this);
		rawEeg.Stop();
		if (filterManager != null)
		{
			filterManager.NewRawData -= FilterManager_NewRawData;
			filterManager.FilteredData -= FilterManager_FilteredData;
		}
	}

	public ISingleEpTest CreateTest(EpSettings settings)
	{
		int sampleLength = (int)(48000.0 / StartSettings.Signal.StimulusRate);
		return new SingleEpTest(settings, RecordHandlerFactory.CreateRecordHandler(RecordHandlerType.MessageBoxRecordHandler, broker, settings.Signal, sampleLength), sampleLength);
	}

	public void Start(ISingleEpTest test)
	{
		if (TestState != TestState.Idle)
		{
			throw new MeasurementRunningException(String.Format("Unable to start a ISingleEpTest when the TestState is: {0}.", (object)TestState));
		}
		if (batteryControl.IsBatteryConnected)
		{
			batteryControl.RunOnBatteryOnly();
		}
		CurrentTest = test;
		CurrentTest.Ended += CurrentTest_Ended;
		((SingleEpTest)test).Start();
		TestState = TestState.Testing;
	}

	private void CurrentTest_Ended(ResponseData responseData, StoppingReason stoppingReason)
	{
		if (batteryControl.IsBatteryConnected)
		{
			batteryControl.RunOnAcPowerSupply();
		}
		CurrentTest.Ended -= CurrentTest_Ended;
		TestState = TestState.Idle;
		CurrentTest = null;
	}

	public void StopTest()
	{
		if (TestState != TestState.Testing)
		{
			throw new MeasurementRunningException(String.Format("There is no running test, TestState is: {0}.", (object)TestState));
		}
		((SingleEpTest)CurrentTest).Stop();
		TestState = TestState.Idle;
		CurrentTest = null;
	}

	public void Pause()
	{
		runningState.RunningChanged(value: false);
	}

	public void Resume()
	{
		runningState.RunningChanged(value: true);
	}

	public IElectrodeImpedanceTest StartElectrodeImpedanceTest()
	{
		//IL_0035: Unknown result type (might be due to invalid IL or missing references)
		//IL_003a: Unknown result type (might be due to invalid IL or missing references)
		if (TestState != TestState.Idle)
		{
			throw new MeasurementRunningException(String.Format("Unable to start electrode impedance test when the TestState is: {0}.", (object)TestState));
		}
		electrodeImpedanceTest.Settings = new ElectrodeImpedanceSettings(settings.PreAmplifierSettings.AmplifierChannels.Value.ToIEnumerable<PreAmplifierChannel>(), 33);
		electrodeImpedanceTest.Start();
		return electrodeImpedanceTest;
	}

	public void SetRejectionSettings(RejectionSettings settings, Nullable<PreAmplifierChannel> channels)
	{
		//IL_0000: Unknown result type (might be due to invalid IL or missing references)
		throw new NotImplementedException();
	}

	private void FilterManager_NewRawData(RawEegData rawEegData)
	{
		this.RawData?.Invoke(rawEegData);
		if (false)
		{
			TraceRmsNoise(rawEegData);
		}
	}

	private void TraceRmsNoise(RawEegData rawEegData)
	{
		if (rawEegData.LeftData != null)
		{
			rmsNoise[0] = UpdateRmsNoise(rawEegData.LeftData.Data, rmsNoise[0]);
		}
		if (rawEegData.RightData != null)
		{
			rmsNoise[1] = UpdateRmsNoise(rawEegData.RightData.Data, rmsNoise[1]);
		}
		if (rawEegData.AuxiliaryData1 != null)
		{
			rmsNoise[2] = UpdateRmsNoise(rawEegData.AuxiliaryData1.Data, rmsNoise[2]);
		}
		if (rawEegData.AuxiliaryData2 != null)
		{
			rmsNoise[3] = UpdateRmsNoise(rawEegData.AuxiliaryData2.Data, rmsNoise[3]);
		}
		eegCounter++;
		if (eegCounter == 20)
		{
			eegCounter = 0;
			CultureInfo invariantCulture = CultureInfo.InvariantCulture;
			Trace.WriteLine(String.Concat((string[])(object)new String[7]
			{
				((Double)(ref rmsNoise[0])).ToString("F2", (IFormatProvider)(object)invariantCulture),
				"\t",
				((Double)(ref rmsNoise[1])).ToString("F2", (IFormatProvider)(object)invariantCulture),
				"\t",
				((Double)(ref rmsNoise[2])).ToString("F2", (IFormatProvider)(object)invariantCulture),
				"\t",
				((Double)(ref rmsNoise[3])).ToString("F2", (IFormatProvider)(object)invariantCulture)
			}));
		}
	}

	private double UpdateRmsNoise(double[] newEeg, double currentNoise)
	{
		double num = 50.0;
		double num2 = Statistics.RootMeanSquare((IEnumerable<double>)(object)newEeg) * 1000000000.0 / Math.Sqrt(24000.0);
		return currentNoise * (num - 1.0) / num + num2 / num;
	}
}
