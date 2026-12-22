export type NovaTextResponse = { type: 'text'; text: string; };

export type NovaBlock = { id?: string; type: string; data?: unknown; metadata?: Record<string, unknown>; };

export type NovaStructuredResponse = { type: 'structured'; blocks: NovaBlock[]; };

export type NovaStatusResponse = { type: 'status'; status: 'idle' | 'thinking' | 'streaming' | 'done' | 'error'; message?: string; };

export type NovaSourcesResponse = { type: 'sources'; sources: unknown[]; };

export type NovaParsedEvent = NovaTextResponse | NovaStructuredResponse | NovaStatusResponse | NovaSourcesResponse;

export function parseNovaEvent(raw: string): NovaParsedEvent | null {
  let parsed: unknown;
  try { parsed = JSON.parse(raw); } catch { return null; }
  if (!parsed || typeof parsed !== 'object') return null;
  const data = parsed as Record<string, unknown>;
  
  // Handle new CanonicalEvent structure (has event_type and payload)
  if (data.event_type && data.payload && typeof data.payload === 'object') {
    const payload = data.payload as Record<string, unknown>;
    if (data.event_type === 'run.failed') {
      return {
        type: 'status',
        status: 'error',
        message: typeof payload.error === 'string' && payload.error ? payload.error : 'An error occurred.',
      };
    }
    if (data.event_type === 'run.completed' || data.event_type === 'message.completed') {
      return { type: 'status', status: 'done' };
    }
    if (data.event_type === 'agent.thinking') {
      return {
        type: 'status',
        status: 'thinking',
        message: typeof payload.status === 'string' && payload.status ? payload.status : 'Thinking...',
      };
    }
    if (data.event_type === 'message.delta' || data.event_type === 'message.completed') {
      // The payload.content is the blocks JSON string
      if (typeof payload.content === 'string' && payload.content) {
         try {
            const parsedBlocks: unknown = JSON.parse(payload.content);
            if (Array.isArray(parsedBlocks)) {
               return { type: 'structured', blocks: parsedBlocks as NovaBlock[] };
            }
         } catch {
            return { type: 'text', text: payload.content };
         }
      }
    }
  }

  // Legacy format support
  if (data.type === 'status') {
    const s = typeof data.status === 'string' ? data.status : '';
    const message = typeof data.message === 'string' ? data.message : undefined;
    if (s === 'error') return { type: 'status', status: 'error', message };
    if (s === 'done') return { type: 'status', status: 'done' };
    return { type: 'status', status: 'thinking', message };
  }
  if (data.type === 'done') return { type: 'status', status: 'done' };
  if (data.type === 'error') {
    return {
      type: 'status',
      status: 'error',
      message: typeof data.message === 'string' && data.message ? data.message : 'An error occurred.',
    };
  }
  if (data.type === 'text') {
    return typeof data.text === 'string' && data.text ? { type: 'text', text: data.text } : null;
  }
  if (data.type === 'sources') return { type: 'sources', sources: Array.isArray(data.sources) ? data.sources : [] };
  if (data.type === 'metadata') return null;

  if (typeof data.chunk === 'string') {
    return data.chunk.length > 0 ? { type: 'text', text: data.chunk } : null;
  }
  if (data.blocks_update && typeof data.blocks_update === 'object') {
    const blocksUpdate = data.blocks_update as Record<string, unknown>;
    if (Array.isArray(blocksUpdate.blocks)) {
      return { type: 'structured', blocks: blocksUpdate.blocks as NovaBlock[] };
    }
  }
  if (Array.isArray(data.blocks) && data.blocks.length > 0) {
    return { type: 'structured', blocks: data.blocks as NovaBlock[] };
  }
  if (data.searchState && typeof data.searchState === 'object') {
    const searchState = data.searchState as Record<string, unknown>;
    if (searchState.status === 'searching') return { type: 'status', status: 'thinking' };
    if (searchState.status === 'complete') {
      return { type: 'sources', sources: Array.isArray(searchState.sources) ? searchState.sources : [] };
    }
    return null;
  }
  if (data.error) return { type: 'status', status: 'error', message: String(data.error) };
  return null;
}
