using System.Collections.Generic;
using System.Reflection;

namespace Demant.PlatformInternal.Interface.HardwareControl.Hardware;

[DefaultMember("Item")]
public interface IOutputControl
{
	IOutput this[int index] { get; }

	IEnumerable<IOutput> Outputs { get; }

	OutputTransducer[] SupportedOutputs { get; }

	int NumberOfOutputChannels { get; }

	IWaveFileControl WaveFile { get; }

	IDictionary<OutputTransducer, int> FixedChannelMapping { get; }
}
