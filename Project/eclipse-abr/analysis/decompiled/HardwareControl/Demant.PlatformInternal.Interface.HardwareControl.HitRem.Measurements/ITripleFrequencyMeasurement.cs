using Demant.Interface.Hardware.HitRem;

namespace Demant.PlatformInternal.Interface.HardwareControl.HitRem.Measurements;

public interface ITripleFrequencyMeasurement : IMeasurement
{
	int Frequency1 { get; set; }

	int Frequency2 { get; set; }

	int Frequency3 { get; set; }

	SimpleMeasurementDelegate NewMeasurement { get; set; }
}
