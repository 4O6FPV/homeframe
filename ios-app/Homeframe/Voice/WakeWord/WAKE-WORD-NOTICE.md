# The wake word in the iPhone and iPad app: notices

The app listens for its wake word with the same code and models as the
Homeframe app for Android tablets (`tv-app/microfeatures`,
`tv-app/tablet/src/main/assets/wakeWords`). These files are bundled in the
app, with this notice and `WAKE-WORD-APACHE-2.0.txt` (the Apache License,
Version 2.0).

## Wake word models (`Models/`)

Unchanged copies, Apache License, Version 2.0:

- `okay_nabu.tflite` and `.json`: Kevin Ahrendt's microWakeWord,
  https://github.com/kahrendt/microWakeWord
- `hey_jarvis`, `hey_mycroft`, `alexa` (`.tflite` and `.json`):
  https://github.com/esphome/micro-wake-word-models (models/v2)

"Alexa" is Amazon's trademark; the model is Apache-2.0, the word is not ours
to brand with.

## TensorFlow Lite Micro microfrontend (`MicroFrontend/tensorflow`)

Copyright 2018 The TensorFlow Authors. Apache License, Version 2.0 (the
header in each file). https://github.com/tensorflow/tflite-micro. Unchanged;
only the files the front end is built from.

## KISS FFT (`MicroFrontend/kissfft`)

Copyright (c) 2003-2010, Mark Borgerding. All rights reserved.
https://github.com/mborgerding/kissfft. Unchanged.

Redistribution and use in source and binary forms, with or without
modification, are permitted provided that the following conditions are met:

* Redistributions of source code must retain the above copyright notice, this
  list of conditions and the following disclaimer.
* Redistributions in binary form must reproduce the above copyright notice,
  this list of conditions and the following disclaimer in the documentation
  and/or other materials provided with the distribution.
* Neither the author nor the names of any contributors may be used to endorse
  or promote products derived from this software without specific prior
  written permission.

THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS"
AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE
IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE ARE
DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT OWNER OR CONTRIBUTORS BE LIABLE
FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL
DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR
SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER
CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY,
OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE
OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.

## The model runner (`LiteModel.swift`)

Homeframe's own: it runs the models' int8 operations with the arithmetic of
TensorFlow Lite's reference kernels, written again in Swift; no TensorFlow
code is copied into it.
