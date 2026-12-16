using Demant.Interface.Hardware.HitRem;

namespace Demant.PlatformInternal.Interface.HardwareControl.Hardware;

public interface IInsituCorrections
{
	CorrectionCurve GenerateInsituCorrection();
}
