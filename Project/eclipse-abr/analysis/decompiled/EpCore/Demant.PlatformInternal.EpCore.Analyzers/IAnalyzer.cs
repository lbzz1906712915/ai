using Demant.PlatformInternal.EpCore.Data;

namespace Demant.PlatformInternal.EpCore.Analyzers;

public interface IAnalyzer
{
	AnalyzerData Process(AnalyzerData analyzerData);

	void Reset();
}
