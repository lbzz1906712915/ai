using System;
using Demant.Interface.Hardware.HitRem;
using Demant.PlatformInternal.Interface.HardwareControl.Hardware;

namespace Demant.PlatformInternal.Interface.HardwareControl.HitRem;

public interface IReferenceControl : IMeasureInputControl
{
	double ReferenceLevel { get; set; }

	double ReferenceTolerance { get; set; }

	ReferenceMethod ReferenceMethod { get; set; }

	int ManualReferenceValue { get; set; }

	IOutput Output { get; set; }

	IOutput SecondaryOutput { get; set; }

	double[] OutputLinearization { get; set; }

	byte[] SubstitutionData { set; }

	double ExtraLevel { get; }

	event Action ReferenceLevelChanged;

	void Apply();
}
