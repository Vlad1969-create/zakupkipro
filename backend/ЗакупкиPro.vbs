Option Explicit
Dim shell, fso, backend, url
Set shell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")

backend = "C:\zakupkipro\backend"
url = "http://localhost:8000/"

Function ServerUp()
    On Error Resume Next
    Dim req
    Set req = CreateObject("MSXML2.XMLHTTP")
    req.Open "GET", url, False
    req.Send
    If Err.Number = 0 Then
        ServerUp = True
    Else
        ServerUp = False
    End If
    On Error GoTo 0
End Function

If Not ServerUp() Then
    shell.CurrentDirectory = backend
    ' 0 = скрытое окно, False = не ждать
    shell.Run "cmd /c uvicorn app.main:app --host 127.0.0.1 --port 8000", 0, False
    Dim i
    For i = 1 To 30
        WScript.Sleep 1000
        If ServerUp() Then Exit For
    Next
End If

shell.Run url, 1, False