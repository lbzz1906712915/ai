using Demant.PlatformInternal.Interface.HardwareControl.Abr;

namespace Demant.PlatformInternal.EpCore.Analyzers.PreAnalyzers;

public interface IPreAnalyzer
{
	EegData[] Process(EegData[] analyzerData);

	void Reset();
}
