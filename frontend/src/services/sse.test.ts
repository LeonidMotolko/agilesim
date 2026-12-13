import { describe, expect, it, vi } from "vitest";

import { SseParser, readEvents, type SseEvent } from "./sse";

/** Feeds the chunks to a parser and returns the events it dispatched. */
function parse(...chunks: string[]): SseEvent[] {
  const events: SseEvent[] = [];
  const parser = new SseParser((event) => events.push(event));
  for (const chunk of chunks) {
    parser.push(chunk);
  }
  return events;
}

/** A finished stream of these chunks, as bytes. */
function bytes(...chunks: (string | Uint8Array)[]): ReadableStream<Uint8Array> {
  const encoder = new TextEncoder();
  return new ReadableStream<Uint8Array>({
    start(controller) {
      for (const chunk of chunks) {
        controller.enqueue(typeof chunk === "string" ? encoder.encode(chunk) : chunk);
      }
      controller.close();
    },
  });
}

describe("SseParser", () => {
  it("reads the events of the live stream with their type and data", () => {
    expect(
      parse(
        'event: ready\ndata: {"session_id": "s1", "retry_ms": 3000}\n\n' +
          'event: change\ndata: {"scope": "team", "id": "t1"}\n\n',
      ),
    ).toEqual([
      { type: "ready", data: '{"session_id": "s1", "retry_ms": 3000}', lastEventId: "" },
      { type: "change", data: '{"scope": "team", "id": "t1"}', lastEventId: "" },
    ]);
  });

  it("puts an event together from chunks that split it anywhere", () => {
    const text = 'event: change\ndata: {"scope": "session", "id": "s1"}\n\n';
    const expected = [
      { type: "change", data: '{"scope": "session", "id": "s1"}', lastEventId: "" },
    ];
    // Every possible split into two chunks, and one character at a time.
    for (let cut = 0; cut <= text.length; cut += 1) {
      expect(parse(text.slice(0, cut), text.slice(cut))).toEqual(expected);
    }
    expect(parse(...text.split(""))).toEqual(expected);
  });

  it("accepts CRLF and CR line breaks, also with CRLF split between chunks", () => {
    const expected = [{ type: "resync", data: "{}", lastEventId: "" }];
    expect(parse("event: resync\r\ndata: {}\r\n\r\n")).toEqual(expected);
    // A CR at the very end of a chunk waits for the next one, which may start with its LF.
    expect(parse("event: resync\rdata: {}\r\r")).toEqual([]);
    expect(parse("event: resync\rdata: {}\r\r", ": ping\n")).toEqual(expected);
    expect(parse("event: resync\r", "\ndata: {}\r", "\n\r", "\n")).toEqual(expected);
  });

  it("ignores comments such as the server's ping", () => {
    expect(parse(": ping\n\n", ":\n\n")).toEqual([]);
    expect(parse(": ping\n", "event: change\n: in between\ndata: x\n\n")).toEqual([
      { type: "change", data: "x", lastEventId: "" },
    ]);
  });

  it("joins several data lines with a line break", () => {
    expect(parse("data: first\ndata:second\ndata\ndata:  fourth\n\n")).toEqual([
      // One space after the colon is dropped, a second one is kept; "data" alone is empty.
      { type: "message", data: "first\nsecond\n\n fourth", lastEventId: "" },
    ]);
  });

  it("does not dispatch an event without data, and drops an unfinished one at the end", () => {
    expect(parse("event: change\n\n", "event: change\ndata: x\n")).toEqual([]);
  });

  it("starts a new event after each blank line and keeps the last id", () => {
    expect(parse("id: 7\nevent: change\ndata: a\n\ndata: b\n\n")).toEqual([
      { type: "change", data: "a", lastEventId: "7" },
      { type: "message", data: "b", lastEventId: "7" },
    ]);
  });

  it("ignores unknown fields and a byte order mark, and keeps a valid retry", () => {
    const events: SseEvent[] = [];
    const parser = new SseParser((event) => events.push(event));
    parser.push("﻿event: ready\nunknown: 1\nretry: 2500\nretry: soon\ndata: {}\n\n");
    expect(events).toEqual([{ type: "ready", data: "{}", lastEventId: "" }]);
    expect(parser.retryMs).toBe(2500);
  });
});

describe("readEvents", () => {
  it("decodes UTF-8 split across chunks and reports every chunk", async () => {
    const encoded = new TextEncoder().encode("data: Café\n\n");
    // "é" takes two bytes: cut between them.
    const cut = encoded.indexOf(0xc3) + 1;
    const events: SseEvent[] = [];
    const onChunk = vi.fn();

    await readEvents(
      bytes(": ping\n\n", encoded.slice(0, cut), encoded.slice(cut)),
      new AbortController().signal,
      (event) => events.push(event),
      onChunk,
    );

    expect(events).toEqual([{ type: "message", data: "Café", lastEventId: "" }]);
    expect(onChunk).toHaveBeenCalledTimes(3);
  });

  it("stops and cancels the stream when the signal aborts", async () => {
    const cancel = vi.fn();
    const stream = new ReadableStream<Uint8Array>({
      start(controller) {
        controller.enqueue(new TextEncoder().encode("event: ready\ndata: {}\n\n"));
      },
      cancel,
    });
    const controller = new AbortController();
    const events: string[] = [];

    const done = readEvents(stream, controller.signal, (event) => {
      events.push(event.type);
      controller.abort();
    });

    await expect(done).resolves.toBeUndefined();
    expect(events).toEqual(["ready"]);
    expect(cancel).toHaveBeenCalled();
  });

  it("rejects when the stream fails", async () => {
    const stream = new ReadableStream<Uint8Array>({
      start(controller) {
        controller.error(new TypeError("network error"));
      },
    });

    await expect(readEvents(stream, new AbortController().signal, () => undefined)).rejects.toThrow(
      "network error",
    );
  });
});
