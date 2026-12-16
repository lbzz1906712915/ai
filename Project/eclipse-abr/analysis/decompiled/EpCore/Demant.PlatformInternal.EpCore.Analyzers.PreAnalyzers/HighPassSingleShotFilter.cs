using System;
using System.Collections;
using System.Collections.Generic;
using System.Linq;
using System.Runtime.CompilerServices;
using Demant.Interface.Hardware.Auxiliary.Definitions;
using Demant.Interface.Hardware.Auxiliary.PreAmplifier.Definitions;
using Demant.PlatformInternal.Interface.HardwareControl.Abr;
using Demant.PlatformInternal.Tools.FilterTools;
using Demant.PlatformInternal.Tools.FilterTools.PreDefinedFilters;

namespace Demant.PlatformInternal.EpCore.Analyzers.PreAnalyzers;

internal class HighPassSingleShotFilter : Object, IPreAnalyzer
{
	[CompilerGenerated]
	private sealed class _003C_003Ec__DisplayClass4_0 : Object
	{
		public double average;

		internal double _003CProcess_003Eb__1(double d)
		{
			return d - average;
		}
	}

	private readonly HighPassFilterType filterType;

	private readonly bool saveAsDetectorData;

	private IFilter[] filters;

	public HighPassSingleShotFilter(HighPassFilterType filterType, bool saveAsDetectorData = false)
	{
		this.filterType = filterType;
		this.saveAsDetectorData = saveAsDetectorData;
		filters = Array.Empty<IFilter>();
	}

	public EegData[] Process(EegData[] analyzerData)
	{
		//IL_007f: Unknown result type (might be due to invalid IL or missing references)
		//IL_0084: Unknown result type (might be due to invalid IL or missing references)
		//IL_0197: Unknown result type (might be due to invalid IL or missing references)
		//IL_019d: Unknown result type (might be due to invalid IL or missing references)
		//IL_01a2: Unknown result type (might be due to invalid IL or missing references)
		//IL_01a8: Unknown result type (might be due to invalid IL or missing references)
		//IL_01ae: Unknown result type (might be due to invalid IL or missing references)
		//IL_01b4: Unknown result type (might be due to invalid IL or missing references)
		//IL_01bd: Unknown result type (might be due to invalid IL or missing references)
		//IL_01c3: Unknown result type (might be due to invalid IL or missing references)
		//IL_01c7: Unknown result type (might be due to invalid IL or missing references)
		//IL_01cd: Unknown result type (might be due to invalid IL or missing references)
		//IL_014c: Unknown result type (might be due to invalid IL or missing references)
		//IL_0152: Unknown result type (might be due to invalid IL or missing references)
		//IL_0157: Unknown result type (might be due to invalid IL or missing references)
		//IL_015d: Unknown result type (might be due to invalid IL or missing references)
		//IL_0163: Unknown result type (might be due to invalid IL or missing references)
		//IL_0169: Unknown result type (might be due to invalid IL or missing references)
		//IL_0172: Unknown result type (might be due to invalid IL or missing references)
		//IL_0178: Unknown result type (might be due to invalid IL or missing references)
		//IL_017c: Unknown result type (might be due to invalid IL or missing references)
		//IL_0182: Unknown result type (might be due to invalid IL or missing references)
		if (filters.Length != analyzerData.Length)
		{
			filters = new IFilter[analyzerData.Length];
			for (int j = 0; j < analyzerData.Length; j++)
			{
				filters[j] = FilterFactory.CreateHighPassFilter(filterType);
			}
		}
		IFilter[] array = filters;
		for (int k = 0; k < array.Length; k++)
		{
			array[k].Reset();
		}
		IEnumerable<EegData> val = Enumerable.Empty<EegData>();
		IEnumerator<ValueTuple<EegData, IFilter>> enumerator = Enumerable.Select<EegData, ValueTuple<EegData, IFilter>>((IEnumerable<EegData>)(object)analyzerData, (Func<EegData, int, ValueTuple<EegData, IFilter>>)([CompilerGenerated] (EegData e, int i) => new ValueTuple<EegData, IFilter>(e, filters[i]))).GetEnumerator();
		try
		{
			while (((IEnumerator)enumerator).MoveNext())
			{
				ValueTuple<EegData, IFilter> current = enumerator.Current;
				EegData item = current.Item1;
				IFilter item2 = current.Item2;
				_003C_003Ec__DisplayClass4_0 CS_0024_003C_003E8__locals0 = new _003C_003Ec__DisplayClass4_0();
				double[] array2 = (saveAsDetectorData ? item.DataDetectorFilter : item.DataRecordingFilter);
				int num = array2.Length;
				CS_0024_003C_003E8__locals0.average = Enumerable.Average((IEnumerable<double>)(object)array2);
				array2 = Enumerable.ToArray<double>(Enumerable.Select<double, double>((IEnumerable<double>)(object)array2, (Func<double, double>)((double d) => d - CS_0024_003C_003E8__locals0.average)));
				array2 = Enumerable.ToArray<double>(Enumerable.Concat<double>(Enumerable.Concat<double>(Enumerable.Reverse<double>((IEnumerable<double>)(object)array2), (IEnumerable<double>)(object)array2), Enumerable.Reverse<double>((IEnumerable<double>)(object)array2)));
				item2.MultipleSamples(array2);
				array2 = Enumerable.ToArray<double>(Enumerable.Reverse<double>((IEnumerable<double>)(object)array2));
				item2.MultipleSamples(array2);
				array2 = Enumerable.ToArray<double>(Enumerable.Reverse<double>(Enumerable.Take<double>(Enumerable.Skip<double>((IEnumerable<double>)(object)array2, num), num)));
				IEnumerable<EegData> obj = val;
				EegData eegData;
				if (!saveAsDetectorData)
				{
					double[] dataRecordingFilter = array2;
					eegData = new EegData(item, default(Nullable<ulong>), null, default(Nullable<bool>), null, null, default(Nullable<int>), null, null, null, null, null, default(Nullable<double>), default(Nullable<PreAmplifierChannel>), dataRecordingFilter);
				}
				else
				{
					double[] dataRecordingFilter = array2;
					eegData = new EegData(item, default(Nullable<ulong>), null, default(Nullable<bool>), null, null, default(Nullable<int>), null, null, null, null, null, default(Nullable<double>), default(Nullable<PreAmplifierChannel>), null, dataRecordingFilter);
				}
				val = Enumerable.Append<EegData>(obj, eegData);
			}
		}
		finally
		{
			if (enumerator != null)
			{
				((IDisposable)enumerator).Dispose();
			}
		}
		return Enumerable.ToArray<EegData>(val);
	}

	public void Reset()
	{
	}
}
