using System;

namespace Demant.PlatformInternal.Interface.HardwareControl.Audiometer;

[Flags]
public enum FilterType : Enum
{
	Undefined = -1,
	None = 0,
	Linear = 1,
	EquivalentFreeField = 2,
	MasterHearingAidHighPass6 = 4,
	MasterHearingAidHighPass12 = 8,
	MasterHearingAidHighPass18 = 0x10,
	MasterHearingAidHfe = 0x20,
	HearingLossSimulator = 0x40,
	MasterHearingAidLowPass6 = 0x80,
	MasterHearingAidLowPass12At1k5 = 0x100,
	MasterHearingAidLowPass18At2k = 0x200,
	MasterHearingAidLowPass12 = 0x400,
	MasterHearingAidLowPass18 = 0x800,
	MasterHearingAidLowPass24 = 0x1000,
	MasterHearingAidHighPass24 = 0x2000,
	ActFilter = 0x4000
}
