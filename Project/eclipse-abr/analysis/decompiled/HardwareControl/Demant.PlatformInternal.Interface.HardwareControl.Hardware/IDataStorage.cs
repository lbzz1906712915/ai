using System.Reflection;

namespace Demant.PlatformInternal.Interface.HardwareControl.Hardware;

[DefaultMember("Item")]
public interface IDataStorage
{
	int NumberOfBlocks { get; }

	int BlockSize { get; }

	byte[] this[int dataSetIndex] { get; set; }
}
