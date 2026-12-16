namespace Demant.PlatformInternal.Interface.HardwareControl.HitRem.Measurements;

public interface IComplexFftMeasurement : IMeasurement
{
	double FrequencyStep { get; }

	int PointCount { get; }

	int SingleMeasurementTime { get; }

	int AverageCount { get; set; }

	FftWindow FftWindow { get; set; }

	ComplexFftMeasurementDelegate NewMeasurement { get; set; }

	ComplexFftMeasurementDelegate NewRawMeasurement { get; set; }
}
