namespace Demant.PlatformInternal.Interface.HardwareControl.Hardware;

public interface IOutput
{
	int Index { get; }

	OutputTransducer Output { get; set; }

	ISignalControl Signal { get; }

	double AttenuatorLevel { get; set; }

	double CalibrationLevel { get; set; }

	bool ExtendedRange { get; set; }

	void SetHardwareCalibration(short offset, double gain, short thd);
}
