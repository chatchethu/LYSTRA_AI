// frontend/lib/streaming/sse.ts

export interface SSEEvent {
  id?: string;
  event?: string;
  data: string;
}

export class SSEParser {
  private buffer: string = '';
  private pendingCR: boolean = false;

  public parse(chunk: string): SSEEvent[] {
    if (!chunk) return [];

    let input = this.pendingCR ? '\r' + chunk : chunk;
    this.pendingCR = input.endsWith('\r');
    if (this.pendingCR) {
      input = input.slice(0, -1);
    }

    this.buffer += input.replace(/\r\n/g, '\n').replace(/\r/g, '\n');
    const events: SSEEvent[] = [];

    let doubleNewlineIdx: number;
    while ((doubleNewlineIdx = this.buffer.indexOf('\n\n')) !== -1) {
      const rawEvent = this.buffer.slice(0, doubleNewlineIdx);
      this.buffer = this.buffer.slice(doubleNewlineIdx + 2);

      const parsed = this.parseEvent(rawEvent);
      if (parsed) {
        events.push(parsed);
      }
    }

    return events;
  }

  public flush(): SSEEvent[] {
    if (this.pendingCR) {
      this.buffer += '\n';
      this.pendingCR = false;
    }
    const remaining = this.buffer.trim();
    this.buffer = '';
    if (!remaining) return [];
    const parsed = this.parseEvent(remaining);
    return parsed ? [parsed] : [];
  }

  private parseEvent(rawEvent: string): SSEEvent | null {
    const lines = rawEvent.split('\n');
    let id: string | undefined;
    let event: string | undefined;
    const dataLines: string[] = [];

    for (const line of lines) {
      if (!line || line.startsWith(':')) continue; // Skip comments

      const colonIdx = line.indexOf(':');
      if (colonIdx === -1) continue;

      const field = line.slice(0, colonIdx).trim();
      const value = line.slice(colonIdx + 1).replace(/^ /, '');

      if (field === 'id') {
        id = value;
      } else if (field === 'event') {
        event = value;
      } else if (field === 'data') {
        dataLines.push(value);
      }
    }

    if (dataLines.length > 0 || event) {
      return {
        id,
        event,
        data: dataLines.join('\n'),
      };
    }
    return null;
  }
}
