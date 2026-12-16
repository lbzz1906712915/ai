using System.Collections;
using System.Collections.Generic;
using System.Reflection;
using Demant.Interface.Hardware.Audiometer;
using Demant.Interface.Hardware.Audiometer.Calibration;

namespace Demant.PlatformInternal.Interface.HardwareControl.Audiometer;

[DefaultMember("Item")]
public interface IAudiometerControl : IEnumerable<IAudiometerChannel>, IEnumerable
{
	int NumberOfAudiometerChannels { get; }

	IAudiometerChannel this[int index] { get; }

	IMonitorControl Monitor1 { get; }

	IMonitorControl Monitor2 { get; }

	IMonitorOutput MonitorOutput { get; }

	IMonitorOutput AssistantMonitorOutput { get; }

	ITalkBackControl TalkBack { get; }

	IAudiometerInput[] AnalogInputs { get; }

	IEnumerable<OutputTransducer> SupportedOutputs { get; }

	IEnumerable<TransducerType> SupportedTypes { get; }

	event PatientResponseDelegate OnPatientResponse;

	event InputDampingChangedDelegate InputDampingChanged;

	IVuMeter NewVuMeter();

	void SetSynchronousToneSwitch(bool toneSwitchStatus, params int[] indexes);

	bool GetSupportsFilter(TransducerType transducerType, SignalType signalType, FilterType filterType);

	int CountSupportedFreeField(TransducerType transducerType);
}
