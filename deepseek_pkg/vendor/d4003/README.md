# D4003 SDK compatibility files

These files are isolated under `mytest` so they do not modify the SDK checkout
or the board root filesystem.

Source image:

```text
https://github.com/sipeed/LicheeRV-Nano-Build
commit d4003f15b35d43ad4842f427050ab2bba0114fa5
```

The static middleware archives in `lib/` were built from the matching
`middleware/v2` source. Headers in `include/` came from the same image source,
including the matching media UAPI and old ION headers.

`rtsp/` contains the CVI RTSP library and Live555 static archives already used
by this SDK. They are linked only into the standalone test executables.
