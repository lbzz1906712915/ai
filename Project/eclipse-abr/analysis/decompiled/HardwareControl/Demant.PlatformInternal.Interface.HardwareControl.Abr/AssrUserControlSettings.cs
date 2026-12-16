using System;
using System.Runtime.CompilerServices;
using Demant.Interface.Hardware.Ep.Definitions;
using Demant.Interface.Hardware.Ep.Settings;

namespace Demant.PlatformInternal.Interface.HardwareControl.Abr;

public class AssrUserControlSettings : Object
{
	[field: CompilerGenerated]
	public OutputTransducer OutputTransducerCh1
	{
		[CompilerGenerated]
		get;
	}

	[field: CompilerGenerated]
	public OutputTransducer OutputTransducerCh2
	{
		[CompilerGenerated]
		get;
	}

	[field: CompilerGenerated]
	public PreAmplifierSettings PreAmplifierSettings
	{
		[CompilerGenerated]
		get;
	}

	[field: CompilerGenerated]
	public static AssrUserControlSettings Default
	{
		[CompilerGenerated]
		get;
	} = new AssrUserControlSettings(OutputTransducer.Headset1Left, OutputTransducer.Headset1Right, PreAmplifierSettings.DefaultEp);


	public AssrUserControlSettings(OutputTransducer outputTransducerCh1, OutputTransducer outputTransducerCh2, PreAmplifierSettings preAmplifierSettings)
	{
		OutputTransducerCh1 = outputTransducerCh1;
		OutputTransducerCh2 = outputTransducerCh2;
		PreAmplifierSettings = preAmplifierSettings;
	}
}
