using System;
using Demant.Interface.Hardware.Auxiliary.PreAmplifier.Definitions;
using Demant.Interface.Hardware.Ep.Settings;

namespace Demant.PlatformInternal.Interface.HardwareControl.Abr;

public interface IPreAmplifierSetup
{
	int SampleLength { get; }

	void Setup(RejectionSettings rejectionSettings, Nullable<PreAmplifierChannel> preAmplifierChannels);

	void Reset();
}
