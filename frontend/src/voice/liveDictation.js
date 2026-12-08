// Live dictation: stream the microphone to the backend (which relays to
// Sarvam) and get words back while the person is still speaking.
import { API_BASE_URL } from "../api/veyroApi";
import { getAccessToken } from "../auth/supabase";

const TARGET_RATE = 16000;
const CHUNK_SAMPLES = 1600; // 100 ms at 16 kHz

// Runs on the audio thread and hands each block of samples to the page.
const WORKLET = `
class Tap extends AudioWorkletProcessor {
  process(inputs) {
    const ch = inputs[0] && inputs[0][0];
    if (ch) this.port.postMessage(ch.slice(0));
    return true;
  }
}
registerProcessor("veyro-tap", Tap);
`;

function dictateUrl() {
  const url = new URL("/voice/dictate", API_BASE_URL);
  url.protocol = url.protocol === "https:" ? "wss:" : "ws:";
  return url.toString();
}

/** Turns float samples at the mic's rate into 16 kHz 16-bit PCM chunks. */
function makeResampler(inputRate, onChunk) {
  const ratio = inputRate / TARGET_RATE;
  let pos = 0; // fractional read position into the incoming stream
  let carry = new Float32Array(0);
  const out = new Int16Array(CHUNK_SAMPLES);
  let filled = 0;

  return (block) => {
    const data = new Float32Array(carry.length + block.length);
    data.set(carry);
    data.set(block, carry.length);
    while (pos + ratio <= data.length) {
      // Average the input samples that fall into this output sample.
      const start = Math.floor(pos);
      const end = Math.min(Math.floor(pos + ratio), data.length);
      let sum = 0;
      for (let i = start; i < end; i++) sum += data[i];
      const v = Math.max(-1, Math.min(1, sum / Math.max(1, end - start)));
      out[filled++] = v < 0 ? v * 0x8000 : v * 0x7fff;
      if (filled === CHUNK_SAMPLES) {
        onChunk(out.slice().buffer);
        filled = 0;
      }
      pos += ratio;
    }
    const keep = Math.floor(pos);
    carry = data.slice(keep);
    pos -= keep;
  };
}

/**
 * Start dictating. Calls onEvent for each server event
 * (transcript.partial, transcript.final, dictation.final, error), onLevel
 * about 20 times a second with the mic's loudness (RMS, 0..1), onStatus
 * ("listening") once audio is flowing, and onDone once when everything is
 * closed. Returns { stop, cancel }.
 */
export async function startLiveDictation({ onEvent, onDone, onLevel, onStatus }) {
  const stream = await navigator.mediaDevices.getUserMedia({
    audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true },
  });
  const context = new AudioContext();
  let finished = false;
  let ws = null;
  let node = null;
  let source = null;

  const releaseMic = () => {
    if (node) node.port.onmessage = null;
    try {
      source?.disconnect();
      node?.disconnect();
    } catch {
      // already disconnected
    }
    stream.getTracks().forEach((t) => t.stop());
    if (context.state !== "closed") context.close().catch(() => {});
  };

  const finish = () => {
    if (finished) return;
    finished = true;
    releaseMic();
    if (ws && ws.readyState <= WebSocket.OPEN) ws.close();
    onDone?.();
  };

  try {
    const moduleUrl = URL.createObjectURL(new Blob([WORKLET], { type: "text/javascript" }));
    await context.audioWorklet.addModule(moduleUrl);
    URL.revokeObjectURL(moduleUrl);
    source = context.createMediaStreamSource(stream);
    node = new AudioWorkletNode(context, "veyro-tap");
  } catch (error) {
    releaseMic();
    throw error;
  }

  const token = await getAccessToken();
  ws = new WebSocket(dictateUrl());
  ws.binaryType = "arraybuffer";

  const resample = makeResampler(context.sampleRate, (chunk) => {
    if (ws.readyState === WebSocket.OPEN) ws.send(chunk);
  });

  // Loudness for the on-screen meter: the peak RMS of each ~50 ms window.
  const levelWindow = Math.round(context.sampleRate * 0.05);
  let levelSamples = 0;
  let levelPeak = 0;
  const measure = (block) => {
    let sum = 0;
    for (let i = 0; i < block.length; i++) sum += block[i] * block[i];
    levelPeak = Math.max(levelPeak, Math.sqrt(sum / block.length));
    levelSamples += block.length;
    if (levelSamples >= levelWindow) {
      onLevel?.(levelPeak);
      levelSamples = 0;
      levelPeak = 0;
    }
  };

  ws.onopen = () => {
    ws.send(JSON.stringify({ token }));
    node.port.onmessage = (e) => {
      resample(e.data);
      measure(e.data);
    };
    onStatus?.("listening");
    source.connect(node);
    // The worklet must be pulled by the graph; its output is silent.
    node.connect(context.destination);
  };
  ws.onmessage = (e) => {
    let data;
    try {
      data = JSON.parse(e.data);
    } catch {
      return;
    }
    if (data.event === "session.end") {
      finish();
      return;
    }
    onEvent?.(data);
    if (data.event === "error" && data.is_fatal) finish();
  };
  ws.onerror = () => {
    if (!finished) onEvent?.({ event: "error", message: "Lost the connection to dictation.", is_fatal: true });
  };
  ws.onclose = finish;

  return {
    /** Stop listening; the last words still arrive before onDone. */
    stop() {
      releaseMic();
      if (ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify({ event: "end" }));
      else finish();
    },
    /** Drop everything now. */
    cancel: finish,
  };
}
