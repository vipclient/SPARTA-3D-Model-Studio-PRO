[Setup]
AppName=SPARTA 3D Model Studio PRO
AppVersion=3.3.0
AppPublisher=SPARTA (CS-SPARTA.COM)
MinVersion=6.1sp1
DefaultDirName={autopf}\SPARTA 3D Model Studio PRO
DefaultGroupName=SPARTA 3D Model Studio PRO
OutputDir=..\release
OutputBaseFilename=SPARTA_3D_Model_Studio_PRO_v3.3.0_InnoSetup_Win7-11_x64
SetupIconFile=sparta_studio.ico
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
Compression=lzma2/max
SolidCompression=yes

[Files]
Source: "..\release\SPARTA_3D_Model_Studio_PRO_x64\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\SPARTA 3D Model Studio PRO"; Filename: "{app}\SPARTA_3D_Model_Studio_PRO.exe"
Name: "{autodesktop}\SPARTA 3D Model Studio PRO"; Filename: "{app}\SPARTA_3D_Model_Studio_PRO.exe"
