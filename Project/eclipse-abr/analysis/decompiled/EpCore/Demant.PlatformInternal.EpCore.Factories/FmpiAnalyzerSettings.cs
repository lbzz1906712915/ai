using System;
using System.Runtime.CompilerServices;
using Demant.Interface.Hardware.Assr.Definitions;
using Demant.Interface.Hardware.Ep.Settings;

namespace Demant.PlatformInternal.EpCore.Factories;

public class FmpiAnalyzerSettings : Object
{
	[field: CompilerGenerated]
	public int DataLength
	{
		[CompilerGenerated]
		get;
	}

	[field: CompilerGenerated]
	public int NumberOfBlocks
	{
		[CompilerGenerated]
		get;
	}

	[field: CompilerGenerated]
	public int EpochsInBlock
	{
		[CompilerGenerated]
		get;
	}

	[field: CompilerGenerated]
	public PassCriteria PassCriteria
	{
		[CompilerGenerated]
		get;
	}

	[field: CompilerGenerated]
	public RegionOfInterest RegionOfInterest
	{
		[CompilerGenerated]
		get;
	}

	[field: CompilerGenerated]
	public int SampleRate
	{
		[CompilerGenerated]
		get;
	}

	public FmpiAnalyzerSettings(int dataLength, int numberOfBlocks, int epochsInBlock, PassCriteria passCriteria, RegionOfInterest regionOfInterest, int sampleRate = 500)
	{
		DataLength = dataLength;
		NumberOfBlocks = numberOfBlocks;
		EpochsInBlock = epochsInBlock;
		PassCriteria = passCriteria;
		RegionOfInterest = regionOfInterest;
		SampleRate = sampleRate;
	}
}
