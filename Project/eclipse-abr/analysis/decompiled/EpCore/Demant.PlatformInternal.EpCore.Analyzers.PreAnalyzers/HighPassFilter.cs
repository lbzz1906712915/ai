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

internal class HighPassFilter : Object, IPreAnalyzer
{
	private readonly Dictionary<PreAmplifierChannel, HighPassFilterType> filterChannels;

	private readonly bool saveAsDetectorData;

	private IFilter[] filters;

	public HighPassFilter(HighPassFilterType filterType, bool saveAsDetectorData = false)
	{
		filterChannels = new Dictionary<PreAmplifierChannel, HighPassFilterType>();
		IEnumerator enumerator = Enum.GetValues(typeof(PreAmplifierChannel)).GetEnumerator();
		try
		{
			while (enumerator.MoveNext())
			{
				PreAmplifierChannel preAmplifierChannel = (PreAmplifierChannel)enumerator.Current;
				filterChannels.Add(preAmplifierChannel, filterType);
			}
		}
		finally
		{
			IDisposable val = (IDisposable)(object)((enumerator is IDisposable) ? enumerator : null);
			if (val != null)
			{
				val.Dispose();
			}
		}
		this.saveAsDetectorData = saveAsDetectorData;
		filters = Array.Empty<IFilter>();
	}

	public HighPassFilter(Dictionary<PreAmplifierChannel, HighPassFilterType> filterChannels, bool saveAsDetectorData = false)
	{
		this.filterChannels = filterChannels;
		this.saveAsDetectorData = saveAsDetectorData;
		filters = Array.Empty<IFilter>();
	}

	public EegData[] Process(EegData[] analyzerData)
	{
		//IL_002f: Unknown result type (might be due to invalid IL or missing references)
		//IL_0034: Unknown result type (might be due to invalid IL or missing references)
		//IL_0075: Unknown result type (might be due to invalid IL or missing references)
		//IL_007a: Unknown result type (might be due to invalid IL or missing references)
		//IL_0108: Unknown result type (might be due to invalid IL or missing references)
		//IL_010e: Unknown result type (might be due to invalid IL or missing references)
		//IL_0113: Unknown result type (might be due to invalid IL or missing references)
		//IL_0119: Unknown result type (might be due to invalid IL or missing references)
		//IL_011f: Unknown result type (might be due to invalid IL or missing references)
		//IL_0125: Unknown result type (might be due to invalid IL or missing references)
		//IL_012e: Unknown result type (might be due to invalid IL or missing references)
		//IL_0134: Unknown result type (might be due to invalid IL or missing references)
		//IL_0138: Unknown result type (might be due to invalid IL or missing references)
		//IL_013e: Unknown result type (might be due to invalid IL or missing references)
		//IL_00be: Unknown result type (might be due to invalid IL or missing references)
		//IL_00c4: Unknown result type (might be due to invalid IL or missing references)
		//IL_00c9: Unknown result type (might be due to invalid IL or missing references)
		//IL_00cf: Unknown result type (might be due to invalid IL or missing references)
		//IL_00d5: Unknown result type (might be due to invalid IL or missing references)
		//IL_00db: Unknown result type (might be due to invalid IL or missing references)
		//IL_00e4: Unknown result type (might be due to invalid IL or missing references)
		//IL_00ea: Unknown result type (might be due to invalid IL or missing references)
		//IL_00ee: Unknown result type (might be due to invalid IL or missing references)
		//IL_00f4: Unknown result type (might be due to invalid IL or missing references)
		if (filters.Length != analyzerData.Length)
		{
			filters = new IFilter[analyzerData.Length];
			for (int j = 0; j < analyzerData.Length; j++)
			{
				filters[j] = FilterFactory.CreateHighPassFilter(filterChannels[analyzerData[j].PreAmplifierChannel.Value]);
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
