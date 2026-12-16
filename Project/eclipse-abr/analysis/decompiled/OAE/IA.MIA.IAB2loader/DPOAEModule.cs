using System.Drawing;
using System.Drawing.Imaging;
using System.IO;
using IA.Common.MIA.Shell;
using IA.MIA.Oae;
using IA.MIA.Oae.Properties;

namespace IA.MIA.IAB2loader;

[ModuleType(Product = "DPOAE", Manufacturer = "IA", FrameworkVersion = "2.0", Priority = 100, Version = "1.1.0.0")]
public class DPOAEModule : OaeLoader
{
	public DPOAEModule()
	{
		string[] instrumentNames = new string[1] { "Eclipse" };
		((Loader)this).ModuleFolderName = "DPOAE";
		((Loader)this).InstrumentNames = instrumentNames;
		MemoryStream memoryStream = new MemoryStream();
		((Image)Resources.DPOAE).Save((Stream)memoryStream, ImageFormat.Png);
		((Loader)this).ModuleBitmap = memoryStream;
		((Loader)this).SoftwareId = "EclipseDP.100";
		((Loader)this).CanEditSession = true;
		((Loader)this).EditFilename = "editEra.iad";
		Initialize();
	}

	private void Initialize()
	{
		((Loader)this).ModuleName = "DPOAE";
	}
}
