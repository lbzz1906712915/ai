using System.Collections.Generic;
using System.Reflection;

namespace Demant.PlatformInternal.Interface.HardwareControl.Hardware;

[DefaultMember("Item")]
public interface IInputControl
{
	IInput this[int index] { get; }

	IEnumerable<IInput> Inputs { get; }

	IEnumerable<SignalType> SupportedSignals { get; }

	MicrophoneInput[] SupportedInputs { get; }

	int NumberOfInputChannels { get; }

	int GetHardwareInputCalibrationVoltage();
}
