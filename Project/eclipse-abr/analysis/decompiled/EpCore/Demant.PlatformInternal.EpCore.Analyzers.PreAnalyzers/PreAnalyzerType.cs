using System;

namespace Demant.PlatformInternal.EpCore.Analyzers.PreAnalyzers;

public enum PreAnalyzerType : Enum
{
	HighPassFilter,
	LowPassFilter,
	HighPassSingleShotFilter,
	LowPassSingleShotFilter,
	DataSaver
}
