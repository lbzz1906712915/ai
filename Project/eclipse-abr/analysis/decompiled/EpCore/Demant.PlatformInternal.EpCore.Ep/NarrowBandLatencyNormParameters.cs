using System;
using System.Runtime.CompilerServices;

namespace Demant.PlatformInternal.EpCore.Ep;

internal class NarrowBandLatencyNormParameters : Object
{
	public static NarrowBandLatencyNormParameters Parameters500Hz => new NarrowBandLatencyNormParameters(500, 0.3738, 19.23076923076923, 0.9976, 243.90243902439022, 0.034, 13.812154696132595, 1.26);

	public static NarrowBandLatencyNormParameters Parameters1000Hz => new NarrowBandLatencyNormParameters(1000, 1.22, 12.51, 0.276, 4099.0, 0.01156, 4.64, 0.98);

	public static NarrowBandLatencyNormParameters Parameters2000Hz => new NarrowBandLatencyNormParameters(2000, 6.8E-09, 5.1, 0.628, 23.9, 0.0292, 16.6, 0.81);

	public static NarrowBandLatencyNormParameters Parameters4000Hz => new NarrowBandLatencyNormParameters(4000, 0.5079, 4.3725404459991255, 0.2793, 85.47008547008546, 0.0242, 18.115942028985508, 0.54);

	[field: CompilerGenerated]
	public int Frequency
	{
		[CompilerGenerated]
		get;
	}

	[field: CompilerGenerated]
	public double Wa1
	{
		[CompilerGenerated]
		get;
	}

	[field: CompilerGenerated]
	public double Ta1
	{
		[CompilerGenerated]
		get;
	}

	[field: CompilerGenerated]
	public double Wa2
	{
		[CompilerGenerated]
		get;
	}

	[field: CompilerGenerated]
	public double Ta2
	{
		[CompilerGenerated]
		get;
	}

	[field: CompilerGenerated]
	public double Bl
	{
		[CompilerGenerated]
		get;
	}

	[field: CompilerGenerated]
	public double Tl
	{
		[CompilerGenerated]
		get;
	}

	[field: CompilerGenerated]
	public double RMSPe
	{
		[CompilerGenerated]
		get;
	}

	public NarrowBandLatencyNormParameters(int frequency, double wa1, double ta1, double wa2, double ta2, double bl, double tl, double rmsPe)
	{
		Frequency = frequency;
		Wa1 = wa1;
		Ta1 = ta1;
		Wa2 = wa2;
		Ta2 = ta2;
		Bl = bl;
		Tl = tl;
		RMSPe = rmsPe;
	}
}
