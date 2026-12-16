using System;
using Demant.Interface.Hardware.Definitions;
using Demant.Interface.Hardware.Ep;
using Demant.Interface.Hardware.Ep.Definitions;

namespace Demant.PlatformInternal.EpCore.Ep;

internal class NarrowBandLatency : Object, INarrowBandLatency
{
	public ValueTuple<double, double> GetLatency(DateTime dateOfBirth, Nullable<DateTime> expectedDateOfBirth, DateTime dateOfMeasurement, StimulusType stimulusType, int frequency, double intensity, TransducerType transducer)
	{
		//IL_0000: Unknown result type (might be due to invalid IL or missing references)
		//IL_0001: Unknown result type (might be due to invalid IL or missing references)
		//IL_0002: Unknown result type (might be due to invalid IL or missing references)
		//IL_0003: Unknown result type (might be due to invalid IL or missing references)
		//IL_001a: Unknown result type (might be due to invalid IL or missing references)
		//IL_001d: Unknown result type (might be due to invalid IL or missing references)
		//IL_0022: Unknown result type (might be due to invalid IL or missing references)
		//IL_0027: Unknown result type (might be due to invalid IL or missing references)
		//IL_0010: Unknown result type (might be due to invalid IL or missing references)
		//IL_0016: Unknown result type (might be due to invalid IL or missing references)
		//IL_002c: Unknown result type (might be due to invalid IL or missing references)
		//IL_0043: Unknown result type (might be due to invalid IL or missing references)
		//IL_003a: Unknown result type (might be due to invalid IL or missing references)
		//IL_0048: Unknown result type (might be due to invalid IL or missing references)
		//IL_0049: Unknown result type (might be due to invalid IL or missing references)
		//IL_004a: Unknown result type (might be due to invalid IL or missing references)
		//IL_004b: Unknown result type (might be due to invalid IL or missing references)
		//IL_0050: Unknown result type (might be due to invalid IL or missing references)
		//IL_0051: Unknown result type (might be due to invalid IL or missing references)
		//IL_0056: Unknown result type (might be due to invalid IL or missing references)
		//IL_0058: Unknown result type (might be due to invalid IL or missing references)
		//IL_0061: Unknown result type (might be due to invalid IL or missing references)
		Nullable<DateTime> val = expectedDateOfBirth;
		Nullable<TimeSpan> val2 = (val.HasValue ? new Nullable<TimeSpan>(dateOfBirth - val.GetValueOrDefault()) : default(Nullable<TimeSpan>));
		TimeSpan val3 = (TimeSpan)(val2.HasValue ? val2.GetValueOrDefault() : new TimeSpan(0, 0, 0, 0));
		TimeSpan age = dateOfMeasurement - dateOfBirth + val3;
		return GetLatency(age, stimulusType, frequency, intensity, transducer);
	}

	public ValueTuple<double, double> GetLatency(TimeSpan age, StimulusType stimulusType, int frequency, double intensity, TransducerType transducer)
	{
		//IL_0001: Unknown result type (might be due to invalid IL or missing references)
		//IL_000b: Unknown result type (might be due to invalid IL or missing references)
		return CalculateLatency(age.Weeks(), stimulusType, frequency, intensity);
	}

	private ValueTuple<double, double> CalculateLatency(double ageInWeeks, StimulusType stimulusType, int frequency, double level)
	{
		//IL_0096: Unknown result type (might be due to invalid IL or missing references)
		//IL_009b: Unknown result type (might be due to invalid IL or missing references)
		//IL_0017: Unknown result type (might be due to invalid IL or missing references)
		//IL_009e: Unknown result type (might be due to invalid IL or missing references)
		//IL_007b: Unknown result type (might be due to invalid IL or missing references)
		//IL_0080: Unknown result type (might be due to invalid IL or missing references)
		if (stimulusType != StimulusType.CeNbChirp)
		{
			return new ValueTuple<double, double>(0.0 / 0.0, 0.0 / 0.0);
		}
		try
		{
			NarrowBandLatencyNormParameters nbChirpParameters = GetNbChirpParameters(frequency);
			double num = BaseLineAdultLatency(level);
			double num2 = nbChirpParameters.Wa1 * Math.Exp((0.0 - ageInWeeks) / nbChirpParameters.Ta1) + nbChirpParameters.Wa2 * Math.Exp((0.0 - ageInWeeks) / nbChirpParameters.Ta2) + nbChirpParameters.Bl * level * Math.Exp((0.0 - ageInWeeks) / nbChirpParameters.Tl);
			return new ValueTuple<double, double>(num + num2, nbChirpParameters.RMSPe);
		}
		catch (ArgumentOutOfRangeException)
		{
			return new ValueTuple<double, double>(0.0 / 0.0, 0.0 / 0.0);
		}
	}

	public double BaseLineAdultLatency(double level)
	{
		return 9.548 + -0.09176 * level + 0.0006968 * Math.Pow(level, 2.0) + -2.725E-06 * Math.Pow(level, 3.0);
	}

	private NarrowBandLatencyNormParameters GetNbChirpParameters(int frequency)
	{
		//IL_005c: Unknown result type (might be due to invalid IL or missing references)
		return frequency switch
		{
			500 => NarrowBandLatencyNormParameters.Parameters500Hz, 
			1000 => NarrowBandLatencyNormParameters.Parameters1000Hz, 
			2000 => NarrowBandLatencyNormParameters.Parameters2000Hz, 
			4000 => NarrowBandLatencyNormParameters.Parameters4000Hz, 
			_ => throw new ArgumentOutOfRangeException(String.Format("No parameters found for {0} Hz.", (object)frequency)), 
		};
	}
}
