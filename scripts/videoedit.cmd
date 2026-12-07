@echo off
rem Runs THIS checkout's videoedit, whatever the global `videoedit` points at. No install, no PYTHONPATH to set.
setlocal
set "VIDEOEDIT_CHECKOUT=%~dp0.."
set "PYTHONPATH=%VIDEOEDIT_CHECKOUT%\src;%PYTHONPATH%"
set "PYTHONIOENCODING=utf-8"
set "VIDEOEDIT_LAUNCHER=%~f0"
python -m video_edit_agent %*
exit /b %ERRORLEVEL%
