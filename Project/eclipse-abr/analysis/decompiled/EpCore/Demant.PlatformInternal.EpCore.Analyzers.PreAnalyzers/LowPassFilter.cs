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

internal class LowPassFilter : Object, IPreAnalyzer
{
	private readonly LowPassFilterType filterType;

	private readonly bool saveAsDetectorData;

	private IFilter[] filters;

	public LowPassFilter(LowPassFilterType filterType, bool saveAsDetectorData = false)
	{
		this.filterType = filterType;
		this.saveAsDetectorData = saveAsDetectorData;
		filters = Array.Empty<IFilter>();
	}

	public EegData[] Process(EegData[] analyzerData)
	{
		//IL_0060: Unknown result type (might be due to invalid IL or missing references)
		//IL_0065: Unknown result type (might be due to invalid IL or missing references)
		//IL_00ef: Unknown result type (might be due to invalid IL or missing references)
		//IL_00f5: Unknown result type (might be due to invalid IL or missing references)
		//IL_00fa: Unknown result type (might be due to invalid IL or missing references)
		//IL_0100: Unknown result type (might be due to invalid IL or missing references)
		//IL_0106: Unknown result type (might be due to invalid IL or missing references)
		//IL_010c: Unknown result type (might be due to invalid IL or missing references)
		//IL_0115: Unknown result type (might be due to invalid IL or missing references)
		//IL_011b: Unknown result type (might be due to invalid IL or missing references)
		//IL_011f: Unknown result type (might be due to invalid IL or missing references)
		//IL_0125: Unknown result type (might be due to invalid IL or missing references)
		//IL_00a5: Unknown result type (might be due to invalid IL or missing references)
		//IL_00ab: Unknown result type (might be due to invalid IL or missing references)
		//IL_00b0: Unknown result type (might be due to invalid IL or missing references)
		//IL_00b6: Unknown result type (might be due to invalid IL or missing references)
		//IL_00bc: Unknown result type (might be due to invalid IL or missing references)
		//IL_00c2: Unknown result type (might be due to invalid IL or missing references)
		//IL_00cb: Unknown result type (might be due to invalid IL or missing references)
		//IL_00d1: Unknown result type (might be due to invalid IL or missing references)
		//IL_00d5: Unknown result type (might be due to invalid IL or missing references)
		//IL_00db: Unknown result type (might be due to invalid IL or missing references)
		if (filters.Length != analyzerData.Length)
		{
			filters = new IFilter[analyzerData.Length];
			for (int j = 0; j < analyzerData.Length; j++)
			{
				filters[j] = FilterFactory.CreateLowPassFilter(filterType);
			}
		}
		EegData[] array = Array.Empty<EegData>();
		IEnumerator<ValueTuple<EegData, IFilter>> enumerator = Enumerable.Select<EegData, ValueTuple<EegData, IFilter>>((IEnumerable<EegData>)(object)analyzerData, (Func<EegData, int, ValueTuple<EegData, IFilter>>)([CompilerGenerated] (EegData e, int i) => new ValueTuple<EegData, IFilter>(e, filters[i]))).GetEnumerator();
		try
		{
			while (((IEnumerator)enumerator).MoveNext())
			{
				ValueTuple<EegData, IFilter> current = enumerator.Current;
				EegData item = current.Item1;
				IFilter item2 = current.Item2;
				double[] array2 = Enumerable.ToArray<double>((IEnumerable<double>)(object)(saveAsDetectorData ? item.DataDetectorFilter : item.DataRecordingFilter));
				item2.MultipleSamples(array2);
				EegData[] array3 = array;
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
				array = Enumerable.ToArray<EegData>(Enumerable.Append<EegData>((IEnumerable<EegData>)(object)array3, eegData));
			}
		}
		finally
		{
			if (enumerator != null)
			{
				((IDisposable)enumerator).Dispose();
			}
		}
		return Enumerable.ToArray<EegData>((IEnumerable<EegData>)(object)array);
	}

	public void Reset()
	{
		IFilter[] array = filters;
		for (int i = 0; i < array.Length; i++)
		{
			array[i].Reset();
		}
	}
}
