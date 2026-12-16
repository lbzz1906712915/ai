namespace Demant.PlatformInternal.Interface.HardwareControl.Hardware;

public interface IBatteryControl
{
	bool IsBatteryConnected { get; }

	bool IsRunningOnBattery { get; }

	bool IsBatteryCharging { get; }

	double BatteryCapacityFull { get; }

	double BatteryCapacityCurrent { get; }

	int TimeToFullCharge { get; }

	int TimeToEmpty { get; }

	double BatteryTemperature { get; }

	void RunOnBatteryOnly();

	void RunOnAcPowerSupply();
}
