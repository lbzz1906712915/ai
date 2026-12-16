using System;
using Demant.Interface.Hardware.Auxiliary.PreAmplifier.Definitions;
using Demant.Interface.Hardware.Ep.Settings;

namespace Demant.PlatformInternal.Interface.HardwareControl.Abr;

public interface ISignalSetter
{
	int SampleLength { get; }

	void Setup(Signal signal, Signal maskingSignal, RejectionSettings rejectionSettings, Nullable<PreAmplifierChannel> amplifierChannels);

	void SetStimulusSignal(Signal signal, Signal maskingSignal);

	void Reset();
}
