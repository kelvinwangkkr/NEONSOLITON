@echo off
rem Sends job 1B to Gemini 4 Neon and saves the answer in outputs\. The key is read from %USERPROFILE%\gemini_key.txt.
cd /d "%~dp0"
"%USERPROFILE%\AppData\Local\Programs\Python\Python312\python.exe" -X utf8 gemini_run.py 1B
echo.
pause
