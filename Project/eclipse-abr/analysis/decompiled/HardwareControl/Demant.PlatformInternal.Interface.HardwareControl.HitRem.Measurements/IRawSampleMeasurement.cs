namespace Demant.PlatformInternal.Interface.HardwareControl.HitRem.Measurements;

public interface IRawSampleMeasurement : IMeasurement
{
	int PointCount { get; }

	int SampleRate { get; }

	int AverageCount { get; set; }

	bool QueueContainsData { get; }

	TimeDelayMeasurementDelegate NewMeasurement { get; set; }

	TimeDelayMeasurementDelegate NewRawMeasurement { get; set; }
}
