PROJECTOR PLAYER
================

A simple video player for the projector. Works with mp4, mkv and most other
video files. Made to run next to EasyWorship.

FIRST TIME
----------
1. Unzip ProjectorPlayer-Windows.zip (right-click > Extract All).
2. Open the ProjectorPlayer folder and double-click ProjectorPlayer.exe.
   Keep the "vlc" folder next to the .exe. Do not move the .exe on its own.
3. In Windows, set the projector to EXTEND (Windows key + P > Extend).

HOW TO USE
----------
1. Click "Open video folder..." and pick the folder with your videos.
   The app remembers it next time.
2. Click a video in the list. It plays (muted) in the PREVIEW on your laptop.
3. Under PROJECTOR, check "Show live on" is the projector screen.
   If you plugged the projector in later, press "Refresh screens".
4. Press SEND LIVE (or F5). The video plays full screen on the projector.
5. Press STOP LIVE (or Esc), or let the video end. The projector window hides
   and EasyWorship shows again.

Extras: Pause live / Resume live, the seek bar, Loop (video restarts by
itself), and Volume for the live video.

IF SOMETHING GOES WRONG
-----------------------
- Windows says a file like "api-ms-win-crt..." is missing: install the
  "Visual C++ Redistributable 2015-2022 (x64)" from Microsoft, then try again.
- Projector not listed: set Extend mode, then press "Refresh screens".
- Errors are saved in: %APPDATA%\ProjectorPlayer\error.log
