using Demant.Interface.Hardware.HitRem;
using Demant.PlatformInternal.Interface.HardwareControl.Hardware;

namespace Demant.PlatformInternal.Interface.HardwareControl.HitRem;

public interface IMeasureInputControl
{
	IInput Input { get; set; }

	void SendCalibration(CorrectionCurve curve);

	void SetMaxLevel(MaxLevels maxLevels);
}
