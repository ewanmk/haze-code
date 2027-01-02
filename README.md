# Haze Code

An agentic coding harness for Windows that runs local models. Tell it what you want and it reads your project, edits the files, runs commands and checks the result in its own browser.

**[Download for Windows](https://github.com/ewanmk/haze-code/releases/latest/download/Haze.Code.Setup.exe)**

The installer isn't signed, so Windows may warn you about it. Click "More info", then "Run anyway".

## Getting started

1. Install it and open Settings > Models.
2. Download a model, or add a `.gguf` file you already have. The app shows which ones fit your PC.
3. Open your project folder and ask for something.

Models are big. The two it recommends are 9 GB and 36 GB. If you have an RTX 50 card, get Qwen4 35B on Basalt, because it's a lot faster.

With two models you can make a stack: one builds, the other checks the result and fixes what's wrong. It takes longer but gets more right.

It asks before it edits a file or runs a command. You can let it do more on its own once you trust it.

If a model suddenly gets very slow, your graphics card is probably full. Close your game or whatever else is using it, then load the model again.

## Running it from source

You need Python 3.12.

```
python launch.pyw
python tests/run.py
python scripts/build_exe.py
```

The first runs the app, the second runs the tests and the third builds it.

Haze Code runs models with [llama.cpp](https://github.com/ggml-org/llama.cpp) and [Basalt](https://github.com/jesdga95/basalt).
