using Demant.Interface.Hardware.HitRem;

namespace Demant.PlatformInternal.Interface.HardwareControl.HitRem.Measurements;

public interface IInputOutputMeasurement : IMeasurement
{
	double StartLevel { get; set; }

	double StopLevel { get; set; }

	int MeasurePoints { get; set; }

	SimpleMeasurementDelegate NewMeasurement { get; set; }
}
