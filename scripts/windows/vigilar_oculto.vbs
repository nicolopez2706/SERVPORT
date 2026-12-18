' Abre el vigilante del portal sin mostrar ninguna ventana (ni siquiera un instante).
' Lo usa la tarea programada "SERVPORT vigilante". No hace falta abrirlo a mano.
Set fso = CreateObject("Scripting.FileSystemObject")
carpeta = fso.GetParentFolderName(WScript.ScriptFullName)
CreateObject("WScript.Shell").Run "powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File """ & carpeta & "\vigilar_portal.ps1""", 0, False
