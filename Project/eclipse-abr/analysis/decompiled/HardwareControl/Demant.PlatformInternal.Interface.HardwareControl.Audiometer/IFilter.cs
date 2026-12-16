using Demant.Interface.Hardware.Audiometer.Calibration;

namespace Demant.PlatformInternal.Interface.HardwareControl.Audiometer;

public interface IFilter
{
	FilterType Filter { get; set; }

	TransducerType TransducerType { get; set; }

	Coupler Coupler { get; set; }

	void SetHearingLossLevel(int frequency, double level);

	void Apply();
}
