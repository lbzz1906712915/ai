using System;
using System.Runtime.CompilerServices;
using Demant.Interface.Hardware.Assr.Definitions;
using Demant.Interface.Hardware.Ep.Definitions;
using Demant.Interface.Hardware.Ep.Settings;

namespace Demant.PlatformInternal.EpCore.Analyzers;

public class AnalyzerSettings : Object
{
	[field: CompilerGenerated]
	public int DataSize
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
	public int BlockSize
	{
		[CompilerGenerated]
		get;
	}

	[field: CompilerGenerated]
	public AverageType AverageType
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

	[field: CompilerGenerated]
	public PassCriteria PassCriteria
	{
		[CompilerGenerated]
		get;
	}

	public AnalyzerSettings(int dataSize, int numberOfBlocks, int blockSize, AverageType averageType, RegionOfInterest regionOfInterest, int sampleRate, PassCriteria passCriteria)
	{
		DataSize = dataSize;
		NumberOfBlocks = numberOfBlocks;
		BlockSize = blockSize;
		AverageType = averageType;
		RegionOfInterest = regionOfInterest;
		SampleRate = sampleRate;
		PassCriteria = passCriteria;
	}
}
