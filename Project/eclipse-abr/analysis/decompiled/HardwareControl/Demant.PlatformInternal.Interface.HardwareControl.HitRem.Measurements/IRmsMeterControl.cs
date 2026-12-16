using Demant.Interface.Hardware.HitRem;

namespace Demant.PlatformInternal.Interface.HardwareControl.HitRem.Measurements;

public interface IRmsMeterControl
{
	IMeasureInputControl MeasureInputControl { get; }

	RmsMeterMeasurementDelegate RmsMeterMeasurement { get; set; }
}
