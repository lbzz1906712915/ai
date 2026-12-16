using System;
using Demant.Interface.Hardware.HitRem;

namespace Demant.PlatformInternal.Interface.HardwareControl.HitRem.Measurements;

public interface IMeasurement
{
	IReferenceControl ReferenceControl { get; }

	IMeasureInputControl MeasureInputControl { get; }

	bool Continuous { get; set; }

	int MeasurementCount { get; set; }

	int SettleTime { get; set; }

	int SettleCycles { get; set; }

	int AverageTime { get; set; }

	int AverageCycles { get; set; }

	int ContinuousDelay { get; set; }

	int PreconditionTime { get; set; }

	bool IgnoreNoise { get; set; }

	bool UseRmsMeter { get; set; }

	Battery BatterySimulator { get; set; }

	int ReadOutTime { get; set; }

	bool CalibrationMode { get; set; }

	Action<int> EndMeasurement { get; set; }

	WarningDelegate Warning { get; set; }

	BatteryCurrentDelegate BatteryMeasurement { get; set; }

	ReferenceDataDelegate NewReferenceData { get; set; }

	bool FirmwareSupportsMeasurement(ref Exception exception);

	void Start();

	void Stop();
}
