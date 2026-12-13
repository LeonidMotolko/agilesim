/**
 * A reader of Server-Sent Events for a stream opened with fetch (live updates). EventSource
 * would parse the stream itself, but it cannot send the Authorization header, so the parsing
 * rules of the WHATWG specification ("event stream interpretation") are kept here.
 */

/** One dispatched event of the stream. */
export interface SseEvent {
  /** The `event:` field, "message" when the server sent none. */
  type: string;
  /** The `data:` lines of the event joined with "\n". */
  data: string;
  /** The last `id:` the stream sent, "" before any. */
  lastEventId: string;
}

/**
 * Turns the text of an event stream, in chunks of any size, into events. A chunk may end in the
 * middle of a line or between the CR and the LF of a line break: the rest waits for the next
 * chunk. Comments (lines starting with ":", the server's pings) and unknown fields are ignored;
 * an event without data is not dispatched, and an unfinished event at the end is dropped.
 */
export class SseParser {
  private readonly onEvent: (event: SseEvent) => void;
  private rest = "";
  private started = false;
  private eventType = "";
  private data = "";
  private lastEventId = "";
  /** The reconnection time the server asked for with `retry:`, or null. */
  retryMs: number | null = null;

  constructor(onEvent: (event: SseEvent) => void) {
    this.onEvent = onEvent;
  }

  push(chunk: string): void {
    let text = this.rest + chunk;
    if (!this.started && text.length > 0) {
      this.started = true;
      // A byte order mark may start the stream; it is not part of the first field.
      if (text.startsWith("﻿")) {
        text = text.slice(1);
      }
    }
    let start = 0;
    let index = 0;
    while (index < text.length) {
      const char = text[index];
      if (char !== "\n" && char !== "\r") {
        index += 1;
        continue;
      }
      if (char === "\r" && index + 1 === text.length) {
        // Maybe the first half of CRLF: decide when the next chunk shows what follows.
        break;
      }
      this.line(text.slice(start, index));
      index += char === "\r" && text[index + 1] === "\n" ? 2 : 1;
      start = index;
    }
    this.rest = text.slice(start);
  }

  private line(line: string): void {
    if (line === "") {
      this.dispatch();
      return;
    }
    if (line.startsWith(":")) {
      return;
    }
    const colon = line.indexOf(":");
    const field = colon < 0 ? line : line.slice(0, colon);
    let value = colon < 0 ? "" : line.slice(colon + 1);
    if (value.startsWith(" ")) {
      value = value.slice(1);
    }
    switch (field) {
      case "event":
        this.eventType = value;
        break;
      case "data":
        this.data += `${value}\n`;
        break;
      case "id":
        if (!value.includes("\0")) {
          this.lastEventId = value;
        }
        break;
      case "retry":
        if (/^\d+$/.test(value)) {
          this.retryMs = Number(value);
        }
        break;
      default:
        break;
    }
  }

  private dispatch(): void {
    const data = this.data;
    const type = this.eventType;
    this.data = "";
    this.eventType = "";
    if (data === "") {
      return;
    }
    this.onEvent({
      type: type === "" ? "message" : type,
      data: data.slice(0, -1),
      lastEventId: this.lastEventId,
    });
  }
}

/**
 * Reads a stream to its end and hands every event to `onEvent`; `onChunk` is called for every
 * chunk that arrives, comments included, so the caller can tell a quiet stream from a dead one.
 * Resolves when the stream ends or `signal` aborts (the stream is then cancelled); rejects when
 * the stream fails. The bytes are decoded as UTF-8 across chunk borders.
 */
export async function readEvents(
  body: ReadableStream<Uint8Array>,
  signal: AbortSignal,
  onEvent: (event: SseEvent) => void,
  onChunk?: () => void,
): Promise<void> {
  const reader = body.getReader();
  const cancel = () => {
    reader.cancel().catch(() => undefined);
  };
  signal.addEventListener("abort", cancel);
  try {
    if (signal.aborted) {
      return;
    }
    const decoder = new TextDecoder();
    const parser = new SseParser(onEvent);
    for (;;) {
      const { done, value } = await reader.read();
      if (done || signal.aborted) {
        break;
      }
      onChunk?.();
      parser.push(decoder.decode(value, { stream: true }));
    }
    if (!signal.aborted) {
      parser.push(decoder.decode());
    }
  } finally {
    signal.removeEventListener("abort", cancel);
    // Stops the download when reading ended for another reason than the end of the stream.
    cancel();
  }
}
