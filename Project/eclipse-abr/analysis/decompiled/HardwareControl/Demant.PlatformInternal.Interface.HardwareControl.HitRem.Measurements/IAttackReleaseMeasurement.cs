using Demant.Interface.Hardware.HitRem;

namespace Demant.PlatformInternal.Interface.HardwareControl.HitRem.Measurements;

public interface IAttackReleaseMeasurement : IMeasurement
{
	double LowLevel { get; set; }

	double HighLevel { get; set; }

	int PreStimulusTime { get; set; }

	int MeasurementTime { get; set; }

	int MeasurePoints { get; set; }

	AttackReleaseMeasurementDelegate NewMeasurement { get; set; }
}
