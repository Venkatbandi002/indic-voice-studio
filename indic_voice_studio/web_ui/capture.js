class ClipRecorder extends AudioWorkletProcessor {
  constructor() {
    super();
    this.block = new Float32Array(2048);
    this.length = 0;
    this.active = true;
    this.port.onmessage = () => {
      this.active = false;
      this.flush();
      this.port.postMessage("done");
    };
  }

  flush() {
    if (this.length) {
      const block = this.block.slice(0, this.length);
      this.port.postMessage(block, [block.buffer]);
      this.length = 0;
    }
  }

  process(inputs) {
    const input = inputs[0]?.[0];
    if (this.active && input) {
      for (const sample of input) {
        this.block[this.length++] = sample;
        if (this.length === this.block.length) this.flush();
      }
    }
    return true;
  }
}

registerProcessor("clip-recorder", ClipRecorder);
