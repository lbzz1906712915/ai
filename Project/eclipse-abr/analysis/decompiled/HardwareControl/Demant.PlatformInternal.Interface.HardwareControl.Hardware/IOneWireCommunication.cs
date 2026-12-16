namespace Demant.PlatformInternal.Interface.HardwareControl.Hardware;

public interface IOneWireCommunication
{
	byte[] Read(OneWireChannel channel, int size);

	void Write(OneWireChannel channel, byte[] data);

	bool IsOneWirePreset(OneWireChannel channel);

	ulong ReadUniqueId(OneWireChannel channel);
}
