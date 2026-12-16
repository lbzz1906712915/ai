using System;
using Demant.Interface.Hardware.Ep.Definitions;
using Demant.PlatformInternal.EpCore.Analyzers;

namespace Demant.PlatformInternal.EpCore.AveragingMethods;

public static class AveragingMethodFactory : Object
{
	public static IAverageMethod CreateAverageMethod(AnalyzerSettings settings)
	{
		//IL_0057: Unknown result type (might be due to invalid IL or missing references)
		return settings.AverageType switch
		{
			AverageType.Normal => new GenericNormalAverage(settings.DataSize), 
			AverageType.Bayesian => new BayesianAverage(settings.DataSize), 
			AverageType.ComplexFft => new ComplexFftAverage(settings.DataSize), 
			AverageType.Fmpi => new FmpiAverage(settings), 
			_ => throw new ArgumentOutOfRangeException(""), 
		};
	}
}
