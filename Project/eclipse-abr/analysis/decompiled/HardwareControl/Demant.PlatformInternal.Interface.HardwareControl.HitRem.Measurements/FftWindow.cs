using System;

namespace Demant.PlatformInternal.Interface.HardwareControl.HitRem.Measurements;

public enum FftWindow : Enum
{
	None,
	Bartlett,
	Hanning,
	Hamming,
	Blackman,
	Gaussian,
	BlackmanHarris,
	FlatTop
}
