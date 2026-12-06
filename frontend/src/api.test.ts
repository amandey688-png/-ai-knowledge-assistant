import { expect, test } from 'vitest'
import { createSSEParser, type ChatEvent } from './api'

function parse(chunks: string[]): ChatEvent[] {
  const events: ChatEvent[] = []
  const feed = createSSEParser((e) => events.push(e))
  chunks.forEach(feed)
  return events
}

test('parses complete frames', () => {
  expect(parse(['data: {"type":"text","text":"Hi"}\n\ndata: {"type":"text","text":"!"}\n\n'])).toEqual([
    { type: 'text', text: 'Hi' },
    { type: 'text', text: '!' },
  ])
})

test('handles a frame split across network chunks', () => {
  expect(parse(['data: {"type":"te', 'xt","text":"Hel', 'lo"}\n', '\n'])).toEqual([{ type: 'text', text: 'Hello' }])
})

test('waits for the frame terminator', () => {
  expect(parse(['data: {"type":"text","text":"partial"}'])).toEqual([])
})

test('skips malformed frames and keeps going', () => {
  expect(parse(['data: {broken\n\ndata: {"type":"error","message":"x"}\n\n'])).toEqual([{ type: 'error', message: 'x' }])
})

test('accepts CRLF line endings and comment lines', () => {
  expect(parse([': keep-alive\r\n\r\ndata: {"type":"start","conversation_id":7}\r\n\r\n'])).toEqual([
    { type: 'start', conversation_id: 7 },
  ])
})

test('text containing blank lines survives JSON encoding', () => {
  const event = { type: 'text', text: 'line one\n\nline two' }
  expect(parse([`data: ${JSON.stringify(event)}\n\n`])).toEqual([event])
})
