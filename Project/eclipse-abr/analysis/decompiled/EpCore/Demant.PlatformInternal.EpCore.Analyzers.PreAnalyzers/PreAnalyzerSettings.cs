using System;
using System.Collections.Generic;
using System.Runtime.CompilerServices;
using Demant.Interface.Hardware.Auxiliary.Definitions;
using Demant.Interface.Hardware.Auxiliary.PreAmplifier.Definitions;

namespace Demant.PlatformInternal.EpCore.Analyzers.PreAnalyzers;

public class PreAnalyzerSettings : Object
{
	[field: CompilerGenerated]
	public HighPassFilterType HighPassFilter
	{
		[CompilerGenerated]
		get;
	}

	[field: CompilerGenerated]
	public LowPassFilterType LowPassFilter
	{
		[CompilerGenerated]
		get;
	}

	[field: CompilerGenerated]
	public bool SaveDataToFile
	{
		[CompilerGenerated]
		get;
	}

	[field: CompilerGenerated]
	public string DataFileName
	{
		[CompilerGenerated]
		get;
	}

	[field: CompilerGenerated]
	public bool UseForDetectorBranch
	{
		[CompilerGenerated]
		get;
	}

	[field: CompilerGenerated]
	public Dictionary<HighPassFilterType, PreAmplifierChannel> HighPassChannels
	{
		[CompilerGenerated]
		get;
	}

	[field: CompilerGenerated]
	public Dictionary<LowPassFilterType, PreAmplifierChannel> LowPassChannels
	{
		[CompilerGenerated]
		get;
	}

	public PreAnalyzerSettings(HighPassFilterType highPassFilter = HighPassFilterType.ButterworthNone, LowPassFilterType lowPassFilter = LowPassFilterType.None, bool saveDataToFile = false, string dataFileName = "", bool useForDetectorBranch = false)
	{
		HighPassFilter = highPassFilter;
		LowPassFilter = lowPassFilter;
		SaveDataToFile = saveDataToFile;
		DataFileName = dataFileName;
		UseForDetectorBranch = useForDetectorBranch;
	}

	public PreAnalyzerSettings(Dictionary<HighPassFilterType, PreAmplifierChannel> highPassChannel, Dictionary<LowPassFilterType, PreAmplifierChannel> lowPassChannel, bool saveDataToFile = false, string dataFileName = "", bool useForDetectorBranch = false)
	{
		HighPassChannels = highPassChannel;
		LowPassChannels = lowPassChannel;
		SaveDataToFile = saveDataToFile;
		DataFileName = dataFileName;
		UseForDetectorBranch = useForDetectorBranch;
	}
}
