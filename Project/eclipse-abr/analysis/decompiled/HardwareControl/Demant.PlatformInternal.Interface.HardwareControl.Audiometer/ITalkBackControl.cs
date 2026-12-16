using Demant.PlatformInternal.Interface.HardwareControl.Hardware;

namespace Demant.PlatformInternal.Interface.HardwareControl.Audiometer;

public interface ITalkBackControl : IInput
{
	double Level { get; set; }

	bool SoundOn { get; set; }

	bool Supported { get; }
}
