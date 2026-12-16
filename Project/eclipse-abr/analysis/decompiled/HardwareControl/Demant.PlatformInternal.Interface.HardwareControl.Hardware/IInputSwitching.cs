using System;
using Demant.Interface.Hardware.Auxiliary.PreAmplifier.Definitions;

namespace Demant.PlatformInternal.Interface.HardwareControl.Hardware;

public interface IInputSwitching
{
	void Setup(Nullable<PreAmplifierChannel> preAmplifierChannels);

	void Reset();
}
