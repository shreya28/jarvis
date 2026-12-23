/*
 * AudioWorklet: microphone audio (whatever the device rate) -> 16 kHz mono 16-bit PCM in 1280-sample
 * frames (80 ms), posted to the page, which forwards them to the wake-word detector.
 * `createDownsampler` is kept free of worklet globals so it can be unit-tested.
 */

function createDownsampler(inRate, outRate, frameSamples) {
  const ratio = inRate / outRate;
  let pos = 0; // fractional read position into the incoming stream, relative to `carry`
  let carry = new Float32Array(0);
  let frame = new Int16Array(frameSamples);
  let filled = 0;

  return function push(input, emit) {
    const data = new Float32Array(carry.length + input.length);
    data.set(carry, 0);
    data.set(input, carry.length);
    while (pos + ratio <= data.length) {
      // Average the input samples that fall into this output sample (simple low-pass + decimate).
      const start = Math.floor(pos);
      const end = Math.min(data.length, Math.floor(pos + ratio));
      let sum = 0;
      for (let i = start; i < end; i++) sum += data[i];
      const v = end > start ? sum / (end - start) : data[start];
      const s = Math.max(-1, Math.min(1, v));
      frame[filled++] = s < 0 ? s * 0x8000 : s * 0x7fff;
      if (filled === frameSamples) {
        emit(frame.buffer);
        frame = new Int16Array(frameSamples);
        filled = 0;
      }
      pos += ratio;
    }
    const keep = Math.floor(pos);
    carry = data.slice(keep);
    pos -= keep;
  };
}

if (typeof registerProcessor === "function") {
  class Pcm16Downsampler extends AudioWorkletProcessor {
    constructor(options) {
      super();
      const target = (options && options.processorOptions && options.processorOptions.targetRate) || 16000;
      // `sampleRate` is the AudioContext's rate, a global inside AudioWorkletGlobalScope.
      this.push = createDownsampler(sampleRate, target, 1280);
    }

    process(inputs) {
      const channel = inputs[0] && inputs[0][0];
      if (channel) this.push(channel, (buf) => this.port.postMessage(buf, [buf]));
      return true;
    }
  }
  registerProcessor("pcm16-downsampler", Pcm16Downsampler);
}
