using System;

namespace Demant.PlatformInternal.Interface.HardwareControl.HitRem.Measurements;

public interface IFftMultiInputsMeasurement : IMeasurement
{
	double FrequencyStep { get; }

	int PointCount { get; }

	int AverageCount { get; set; }

	int SingleMeasurementTime { get; }

	FftWindow FftWindow { get; set; }

	IMeasureInputControl[] MeasureInputControls { get; }

	Action<double[][]> NewMeasurement { get; set; }

	Action<double[][]> NewRawMeasurement { get; set; }

	void RestartAverage();
}
