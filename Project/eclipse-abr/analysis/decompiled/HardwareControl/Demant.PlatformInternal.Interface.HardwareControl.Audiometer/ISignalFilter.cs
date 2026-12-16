namespace Demant.PlatformInternal.Interface.HardwareControl.Audiometer;

public interface ISignalFilter
{
	double Gain { get; }

	double SplLevel { get; }

	double[] Coefficients { get; }

	bool SignalLevelReducedBecauseOfMaximal { get; }

	double SingleSample(double sample);

	void MultipleSamples(double[] samples);

	void Reset();
}
