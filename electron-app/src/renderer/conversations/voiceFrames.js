// What the voice frames do to a conversation: speech, playback, and what the user
// said. Split from frames.js, which holds the rest; the same shape, one handler per
// frame type.

import { audioPlayer, base64ToInt16 } from '../audio'
import { nextId, userMessage } from './messages'

export const VOICE_HANDLERS = {
  speech_started(s, _msg) {
    // The user is talking — cut off any agent audio still playing (barge-in).
    // But with barge-in off, a "speech onset" during playback is almost
    // always the agent's own audio echo / room noise: DON'T stop a reply
    // that's still playing, or it gets chopped mid-sentence. A real user
    // interrupt goes through the Stop button (interrupt()).
    if (s.bargeIn || !audioPlayer.isPlaying()) s._stopPlayback()
  },
  transcript(s, msg) {
    // STT of the user's spoken utterance becomes the user turn.
    s._setMessages((cur) => [...cur, userMessage(msg.text)])
    s._set({ busy: true })
  },
  audio_chunk(s, msg) {
    try {
      const pcm = base64ToInt16(msg.pcm)
      const sr = msg.sample_rate || 22050
      audioPlayer.enqueuePcm(pcm, sr)
      // Retain the chunk on the streaming assistant message so the Voice UI
      // can offer a ▶ replay of this turn's spoken reply.
      s._appendToStreaming((m) => ({
        ...m,
        audioChunks: [...(m.audioChunks || []), pcm],
        audioSampleRate: sr,
      }))
      // The live reply is now audible — light up this message's Stop toggle
      // and name this conversation as the one the titlebar transport drives.
      if (s.streamingId) s._watchPlayback(s.streamingId)
    } catch {
      /* ignore */
    }
  },
  speaking_start(s, _msg) {
    s._set({ speaking: true })
  },
  speaking_end(s, _msg) {
    s._set({ speaking: false })
  },
  clarify(s, msg) {
    // Low-confidence ASR: the agent turn was skipped on purpose. Show a
    // gentle re-prompt instead of running on a garbled transcript. A
    // turn_end follows to release the busy/speaking state. Never let a stray
    // low-confidence "utterance" (usually background noise) stop a reply
    // that's still playing.
    if (s.bargeIn || !audioPlayer.isPlaying()) s._stopPlayback()
    s._setMessages((cur) => [
      ...cur,
      {
        id: nextId(),
        role: 'assistant',
        text: msg.message || "I didn't quite catch that. Could you say it again?",
        events: [],
        clarify: true,
      },
    ])
  },
}
