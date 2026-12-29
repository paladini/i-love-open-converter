#ifndef Bundle
#error Supply an absolute path to the verified bundle using /DBundle=...
#endif

[Setup]
AppId=ILOC-Windows-Prototype
AppName=I Love Open Converter (Prototype)
AppVersion=0.1
DefaultDirName={localappdata}\Programs\ILOC-Prototype
DisableDirPage=yes
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
SetupIconFile={#Bundle}\i_love_open_converter\static\brand\favicon.ico
UninstallDisplayIcon={app}\i_love_open_converter\static\brand\favicon.ico
OutputDir={#Bundle}\..\installer
OutputBaseFilename=ILOC-Prototype-x64
Compression=lzma2
SolidCompression=yes
#ifndef UnsignedDeveloperBuild
SignTool=ILOC
SignedUninstaller=yes
#endif

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"
Name: "brazilianportuguese"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"

[Files]
Source: "{#Bundle}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs

[Icons]
Name: "{userprograms}\I Love Open Converter (Prototype)"; Filename: "{app}\python.exe"; Parameters: "-IB ""{app}\launch.py"""; WorkingDir: "{app}"; IconFilename: "{app}\i_love_open_converter\static\brand\favicon.ico"

[Run]
Filename: "{app}\python.exe"; Parameters: "-IB ""{app}\launch.py"""; WorkingDir: "{app}"; Description: "{cm:LaunchProgram,I Love Open Converter}"; Flags: postinstall unchecked nowait skipifsilent
