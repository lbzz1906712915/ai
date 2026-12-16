using Demant.Interface.Hardware.HitRem;

namespace Demant.PlatformInternal.Interface.HardwareControl.HitRem.Measurements;

public interface ISweepOctaveMeasurement : IMeasurement, ISubstitutionReferenceControl
{
	SweepResolution Resolution { get; set; }

	int StartFrequency { get; set; }

	int StopFrequency { get; set; }

	FrequencyMeasurementDelegate NewMeasurement { get; set; }
}
