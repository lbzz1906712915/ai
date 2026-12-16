using System;
using Demant.Interface.Hardware.Auxiliary.PreAmplifier.Definitions;
using Demant.Interface.Hardware.Ep.Definitions;

namespace Demant.PlatformInternal.Interface.HardwareControl.Abr;

public interface IRawEeg
{
	event Action<EegData[]> NewData;

	void Start(Nullable<PreAmplifierChannel> preAmplifierChannels, PreAmplifierGain[] preAmplifierGains);

	void Stop();
}
