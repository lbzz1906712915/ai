using Demant.Interface.Hardware.HitRem;

namespace Demant.PlatformInternal.Interface.HardwareControl.HitRem.Measurements;

public interface IRmsMeasurement : IMeasurement
{
	SimpleMeasurementDelegate NewMeasurement { get; set; }
}
