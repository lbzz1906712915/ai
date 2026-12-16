using System;
using System.Collections.Generic;
using System.Linq;
using Demant.CommonTools.Collections;
using Demant.Interface.Hardware.Ep.Definitions;
using Demant.Interface.Hardware.Ep.Settings;
using Demant.PlatformInternal.Tools.SignalTools;

namespace Demant.PlatformInternal.EpCore.SignalGeneration;

public class EpSignalProvider : Object
{
	private Signal signal;

	private readonly SignalProviderFormat format;

	private byte[] data;

	private int position;

	private int signalLength;

	private const int SampleRate = 48000;

	private readonly object lockObject = (object)new Object();

	public EpSignalProvider(Signal signal, SignalProviderFormat format)
	{
		//IL_0001: Unknown result type (might be due to invalid IL or missing references)
		//IL_000b: Expected O, but got Unknown
		this.signal = signal;
		this.format = format;
		Initialize();
	}

	public void SetOutputLevel(int outputLevel)
	{
		signal = new Signal(signal.StimulusType, signal.StimulusRate, signal.Frequency, signal.Level, signal.TransducerType, signal.SignalDescriptor);
	}

	public byte[] GetBuffer(int bufferSize)
	{
		byte[] result;
		lock (lockObject)
		{
			result = ((bufferSize + position <= signalLength) ? Enumerable.ToArray<byte>(Enumerable.Take<byte>(Enumerable.Skip<byte>((IEnumerable<byte>)(object)data, position), bufferSize)) : Enumerable.ToArray<byte>(Enumerable.Concat<byte>(Enumerable.Take<byte>(Enumerable.Skip<byte>((IEnumerable<byte>)(object)data, position), signalLength - position), Enumerable.Take<byte>((IEnumerable<byte>)(object)data, bufferSize + position - signalLength))));
		}
		position += bufferSize;
		if (position >= signalLength)
		{
			position -= signalLength;
		}
		return result;
	}

	private void Initialize()
	{
		position = 0;
		int fftSize = (int)(48000.0 / signal.StimulusRate);
		if (signal.StimulusType == StimulusType.NoStimulus)
		{
			lock (lockObject)
			{
				data = Enumerable.ToArray<byte>(Enumerable.Repeat<byte>((byte)0, 2048));
			}
		}
		OctaveFrequencySpan octaveFrequencySpan = SignalProviderTools.GetOctaveFrequencySpan(signal.StimulusType, signal.Frequency);
		bool isChirp = signal.StimulusType != StimulusType.Click;
		double[] array = Enumerable.ToArray<double>((IEnumerable<double>)(object)new CeChirpGenerator().GenerateChirp(1, fftSize, octaveFrequencySpan, isChirp, isAlternating: false, signal.Level));
		double[] array2 = Enumerable.ToArray<double>((IEnumerable<double>)(object)array);
		while (array2.Length < 2048)
		{
			array2 = Enumerable.ToArray<double>(Enumerable.Concat<double>((IEnumerable<double>)(object)array2, (IEnumerable<double>)(object)array));
		}
		double scale = 32700.0 / Math.Max(Enumerable.Max((IEnumerable<double>)(object)array2), Math.Abs(Enumerable.Min((IEnumerable<double>)(object)array2)));
		array2 = Enumerable.ToArray<double>(((IEnumerable<double>)(object)array2).Scale(scale));
		lock (lockObject)
		{
			data = SignalProviderTools.CreateByteArray(array2, format);
		}
		signalLength = data.Length;
	}
}
