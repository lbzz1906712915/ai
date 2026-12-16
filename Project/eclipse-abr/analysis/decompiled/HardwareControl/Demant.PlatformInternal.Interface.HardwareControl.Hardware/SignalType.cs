using System;
using System.Reflection;

namespace Demant.PlatformInternal.Interface.HardwareControl.Hardware;

[Flags]
[Obfuscation]
public enum SignalType : Enum
{
	Off = 0,
	PureTone = 1,
	WarbleTone = 2,
	NarrowBandNoise = 3,
	WhiteNoise = 4,
	SpeechNoise = 5,
	HardwareInput = 6,
	WaveFileLeft = 0xA,
	WaveFileRight = 0xB,
	DuplicateSignal = 0xC,
	InvertSignal = 0x1000000C,
	PinkNoise = 0x12,
	Chirp = 0x13,
	WhiteNoiseBandLimited = 0x14,
	PseudoRandomNoise = 0x15,
	PediatricNoise = 0x10000013,
	PseudoRandomNarrowBandNoise = 0x10000003,
	PseudoRandomSpeechNoise = 0x10000005,
	PseudoRandomPinkNoise = 0x10000012,
	Act = 0x16
}
