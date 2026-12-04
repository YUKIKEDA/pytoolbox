pytoolbox Portable (Windows x64)
================================

1. Quick start (Web GUI):
   Double-click "start.bat".
   It starts the local server in the background and opens an isolated app window.
   Closing the app window automatically stops the background server.
   Run "start.bat --debug" from a terminal if you want to see console logs.

2. CLI usage:
   pytoolbox.bat list
   pytoolbox.bat --help

Locks, logs, and execution history are stored in the local "state" folder next
to start.bat unless PYTOOLBOX_STATE_DIR is already set in your environment.
