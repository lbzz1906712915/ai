using Demant.Interface.Hardware.HitRem;

namespace Demant.PlatformInternal.Interface.HardwareControl.HitRem;

public interface IHitRemInputControl
{
	void SendCalibration(CorrectionCurve curve);

	void SetMaxLevel(MaxLevels maxLevels);
}
