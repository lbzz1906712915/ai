using System;

namespace Demant.PlatformInternal.EpCore.Analyzers;

public enum AnalyzerType : Enum
{
	BufferSplitter,
	CorrelationAnalyzer,
	MergedRejection,
	RejectionSkip,
	SinglePointAnalyzer,
	SweepCounting,
	FmpiDetector,
	AverageCalculator
}
