using System;
using System.Runtime.CompilerServices;
using Demant.Interface.Hardware.Assr.Definitions;

namespace Demant.Interface.Hardware.Ep.Data;

public class QualityMeasure : Object
{
	public static QualityMeasure Default => new QualityMeasure(0.0, 0.0, 1.7976931348623157E+308, hasPassed: false, 0.0, 1.7976931348623157E+308, 0.0);

	[field: CompilerGenerated]
	public double TestValue
	{
		[CompilerGenerated]
		get;
	}

	[field: CompilerGenerated]
	public double FValue
	{
		[CompilerGenerated]
		get;
	}

	[field: CompilerGenerated]
	public double CriticalFValue
	{
		[CompilerGenerated]
		get;
	}

	[field: CompilerGenerated]
	public bool HasPassed
	{
		[CompilerGenerated]
		get;
	}

	[field: CompilerGenerated]
	public double SNR
	{
		[CompilerGenerated]
		get;
	}

	[field: CompilerGenerated]
	public double ResidualNoise
	{
		[CompilerGenerated]
		get;
	}

	[field: CompilerGenerated]
	public double PValue
	{
		[CompilerGenerated]
		get;
	}

	[field: CompilerGenerated]
	public double DofNumerator
	{
		[CompilerGenerated]
		get;
	}

	[field: CompilerGenerated]
	public double DofDenominator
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
	public int MaximumStatisticalTests
	{
		[CompilerGenerated]
		get;
	}

	public QualityMeasure(double testValue, double fValue, double criticalFValue, bool hasPassed, double snr, double residualNoise, double pValue, double dofNumerator = 5.0, double dofDenominator = 100.0, PassCriteria passCriteria = PassCriteria.Pass95Pct, int maximumStatisticalTests = 100)
	{
		TestValue = testValue;
		FValue = fValue;
		CriticalFValue = criticalFValue;
		HasPassed = hasPassed;
		SNR = snr;
		ResidualNoise = residualNoise;
		PValue = pValue;
		DofNumerator = dofNumerator;
		DofDenominator = dofDenominator;
		PassCriteria = passCriteria;
		MaximumStatisticalTests = maximumStatisticalTests;
	}

	public override string ToString()
	{
		return String.Concat((string[])(object)new String[9]
		{
			"QualityMeasure\n",
			String.Format("  TestValue: {0}\n", (object)TestValue),
			String.Format("  FValue: {0}\n", (object)FValue),
			String.Format("  CriticalFValue: {0}\n", (object)CriticalFValue),
			String.Format("  HasPassed: {0}\n", (object)HasPassed),
			String.Format("  SNR: {0}\n", (object)SNR),
			String.Format("  ResidualNoise: {0}\n", (object)ResidualNoise),
			String.Format("  DofNumerator: {0}\n", (object)DofNumerator),
			String.Format("  DofDenominator: {0}\n", (object)DofDenominator)
		});
	}
}
You are not using the latest version of the tool, please update.
Latest version is '11.3.0.10298' (yours is '8.2.0.7535-95108c96')
