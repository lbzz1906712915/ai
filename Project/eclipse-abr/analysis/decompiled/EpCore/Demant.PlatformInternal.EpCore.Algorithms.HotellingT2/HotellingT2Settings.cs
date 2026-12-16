using System;
using System.Runtime.CompilerServices;

namespace Demant.PlatformInternal.EpCore.Algorithms.HotellingT2;

public class HotellingT2Settings : Object
{
	[field: CompilerGenerated]
	public int NumberOfExtractedFeatures
	{
		[CompilerGenerated]
		get;
	}

	[field: CompilerGenerated]
	public int FirstIndexToAnalyze
	{
		[CompilerGenerated]
		get;
	}

	[field: CompilerGenerated]
	public int NumberOfPointsToAnalyze
	{
		[CompilerGenerated]
		get;
	}

	[field: CompilerGenerated]
	public Bootstrap Bootstrap
	{
		[CompilerGenerated]
		get;
	}

	[field: CompilerGenerated]
	public int NumberOfBootstrapping
	{
		[CompilerGenerated]
		get;
	}

	[field: CompilerGenerated]
	public int NumberOfThreadsForBootstrapping
	{
		[CompilerGenerated]
		get;
	}

	[field: CompilerGenerated]
	public double AlphaValue
	{
		[CompilerGenerated]
		get;
	}

	[field: CompilerGenerated]
	public int MaxNumberOfEpochs
	{
		[CompilerGenerated]
		get;
	}

	[field: CompilerGenerated]
	public int NumberOfCgstStages
	{
		[CompilerGenerated]
		get;
	}

	[field: CompilerGenerated]
	public int NumberOfEpochForEachStatisticalTest
	{
		[CompilerGenerated]
		get;
	}

	public HotellingT2Settings(int numberOfExtractedFeatures = 25, int numberOfEpochForEachStatisticalTest = 200, int firstIndexToAnalyze = 0, int numberOfPointsToAnalyze = 75, Bootstrap bootstrap = Bootstrap.FrequencyDomain, int numberOfBootstrapping = 1000, int numberOfThreadsForBootstrapping = 8, double alphaValue = 0.05, int maxNumberOfEpochs = 4000, int numberOfCgstStages = 10)
	{
		NumberOfExtractedFeatures = numberOfExtractedFeatures;
		NumberOfEpochForEachStatisticalTest = numberOfEpochForEachStatisticalTest;
		FirstIndexToAnalyze = firstIndexToAnalyze;
		NumberOfPointsToAnalyze = numberOfPointsToAnalyze;
		Bootstrap = bootstrap;
		NumberOfBootstrapping = numberOfBootstrapping;
		NumberOfThreadsForBootstrapping = numberOfThreadsForBootstrapping;
		AlphaValue = alphaValue;
		MaxNumberOfEpochs = maxNumberOfEpochs;
		NumberOfCgstStages = numberOfCgstStages;
	}
}
