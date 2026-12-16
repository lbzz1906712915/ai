using System;
using System.Globalization;
using System.Runtime.CompilerServices;

namespace Demant.PlatformInternal.EpCore.Algorithms.HotellingT2;

public class HotellingT2Result : Object
{
	[field: CompilerGenerated]
	public double HotellingT2Value
	{
		[CompilerGenerated]
		get;
	}

	[field: CompilerGenerated]
	public double TestValue
	{
		[CompilerGenerated]
		get;
	}

	[field: CompilerGenerated]
	public HotellingT2CGSTResult HotellingT2CGSTResult
	{
		[CompilerGenerated]
		get;
	}

	[field: CompilerGenerated]
	public int NumberOfEpochs
	{
		[CompilerGenerated]
		get;
	}

	[field: CompilerGenerated]
	public double Efficacy
	{
		[CompilerGenerated]
		get;
	}

	[field: CompilerGenerated]
	public double Futility
	{
		[CompilerGenerated]
		get;
	}

	public HotellingT2Result(double hotellingT2Value, double testValue, HotellingT2CGSTResult hotellingT2CGSTResult, int numberOfEpochs, double efficacy, double futility)
	{
		HotellingT2Value = hotellingT2Value;
		TestValue = testValue;
		HotellingT2CGSTResult = hotellingT2CGSTResult;
		NumberOfEpochs = numberOfEpochs;
		Efficacy = efficacy;
		Futility = futility;
	}

	public override string ToString()
	{
		CultureInfo invariantCulture = CultureInfo.InvariantCulture;
		String[] obj = new String[8]
		{
			"HT2: ",
			default(String),
			default(String),
			default(String),
			default(String),
			default(String),
			default(String),
			default(String)
		};
		double num = HotellingT2Value;
		obj[1] = ((Double)(ref num)).ToString("F2", (IFormatProvider)(object)invariantCulture);
		obj[2] = "\tTestValue: ";
		num = TestValue;
		obj[3] = ((Double)(ref num)).ToString("F2", (IFormatProvider)(object)invariantCulture);
		obj[4] = "\tEfficacy: ";
		num = Efficacy;
		obj[5] = ((Double)(ref num)).ToString("F2", (IFormatProvider)(object)invariantCulture);
		obj[6] = "\tFutility: ";
		num = Futility;
		obj[7] = ((Double)(ref num)).ToString("F2", (IFormatProvider)(object)invariantCulture);
		return String.Concat((string[])(object)obj);
	}
}
