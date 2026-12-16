using Demant.Interface.Hardware.HitRem;

namespace Demant.PlatformInternal.Interface.HardwareControl.HitRem.Measurements;

public interface IFftMeasurement : IMeasurement, ISubstitutionReferenceControl
{
	double FrequencyStep { get; }

	int PointCount { get; }

	int SingleMeasurementTime { get; }

	int AverageCount { get; set; }

	FftWindow FftWindow { get; set; }

	FftMeasurementDelegate NewMeasurement { get; set; }

	FftMeasurementDelegate NewRawMeasurement { get; set; }

	bool ComplexAverage { get; set; }
}
