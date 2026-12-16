using Demant.Interface.Hardware.HitRem;

namespace Demant.PlatformInternal.Interface.HardwareControl.HitRem.Measurements;

public interface ISingleFrequencyMeasurement : IMeasurement
{
	FrequencyMeasurementDelegate NewMeasurement { get; set; }
}
