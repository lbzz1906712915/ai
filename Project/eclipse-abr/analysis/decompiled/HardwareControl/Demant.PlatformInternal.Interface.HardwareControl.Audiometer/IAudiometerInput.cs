using System;

namespace Demant.PlatformInternal.Interface.HardwareControl.Audiometer;

public interface IAudiometerInput
{
	double InputDamping { get; set; }

	Nullable<bool> Boost25dB { get; set; }

	event InputDampingChangedDelegate InputDampingChanged;
}
