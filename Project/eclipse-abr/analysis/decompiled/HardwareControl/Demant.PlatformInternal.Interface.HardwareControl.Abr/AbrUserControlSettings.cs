using System;
using System.Runtime.CompilerServices;
using Demant.Interface.Hardware.Definitions;
using Demant.Interface.Hardware.Ep.Definitions;
using Demant.Interface.Hardware.Ep.Settings;

namespace Demant.PlatformInternal.Interface.HardwareControl.Abr;

public class AbrUserControlSettings : Object
{
	[field: CompilerGenerated]
	public Ear IpsiSide
	{
		[CompilerGenerated]
		get;
	}

	[field: CompilerGenerated]
	public OutputTransducer OutputTransducer
	{
		[CompilerGenerated]
		get;
	}

	[field: CompilerGenerated]
	public Signal Signal
	{
		[CompilerGenerated]
		get;
	}

	[field: CompilerGenerated]
	public OutputTransducer MaskingTransducer
	{
		[CompilerGenerated]
		get;
	}

	[field: CompilerGenerated]
	public PreAmplifierSettings PreAmplifierSettings
	{
		[CompilerGenerated]
		get;
		[CompilerGenerated]
		private set;
	}

	[field: CompilerGenerated]
	public static AbrUserControlSettings Default
	{
		[CompilerGenerated]
		get;
	} = new AbrUserControlSettings(Ear.None, OutputTransducer.Off, Signal.Off, OutputTransducer.Off, PreAmplifierSettings.DefaultAllChannels);


	public AbrUserControlSettings(Ear ipsiSide, OutputTransducer outputTransducer, Signal signal, OutputTransducer maskingTransducer, PreAmplifierSettings preAmplifierSettings)
	{
		IpsiSide = ipsiSide;
		OutputTransducer = outputTransducer;
		Signal = signal;
		MaskingTransducer = maskingTransducer;
		PreAmplifierSettings = preAmplifierSettings;
	}
}
